import { useQuery } from "@tanstack/react-query";
import { useLocation, useNavigate } from "@tanstack/react-router";
import { useState } from "react";
import { flushSync } from "react-dom";

import { newChatChoicesQuery } from "@/api/chat-choice-queries";
import type { Schemas } from "@/api/client";
import { LIMITS } from "@/api/limits";
import { useCommitPlan, useNewTask } from "@/api/planning-queries";
import { usePrepareOnOpen, usePrepareOnType } from "@/api/prepare-queries";
import { useTask } from "@/api/task-queries";
import { TaskCrumbs } from "@/components/plan/plan-header";
import type { PlanTab } from "@/components/plan/plan-panel";
import { CreatedTasks, PlanEnded } from "@/components/plan/planning-parts";
import { Plan } from "@/components/plan/planning-panel";
import { CommitButton } from "@/components/plan/session-actions";
import { AnswerButton, AnswerRow, AnswerSection } from "@/components/plan/task-answer";
import { useAnswer } from "@/components/plan/use-answer";
import { FirstMessage, SessionView } from "@/components/plan/session-view";
import { TaskFirstMessage } from "@/components/plan/task-first-message";
import { useSession } from "@/components/plan/use-session";
import { Empty, ErrorState, Loading } from "@/components/states";
import { useReadOnly } from "@/lib/access";
import { ANSWER_FIRST } from "@/lib/chat-questions";
import { commitWhy, notComplete } from "@/lib/commit-why";
import { PAGE_CLASSES } from "@/lib/page";
import { latestChanges } from "@/lib/plan-changes";
import { isDiscarded } from "@/lib/planning-draft";
import { asApplied, asProposal, onlyUpdates } from "@/lib/proposal";
import { outputData } from "@/lib/session-outputs";
import { SessionVariantContext } from "@/lib/session-variant";
import { isSessionTaskKey } from "@/lib/task-key";
import { cn } from "@/lib/utils";

// The planning chat (docs/spec/ui-chats.md, Planning view), the session page's planning variant
// (`SessionView`, shared with AI edit's), opened beside the Chats list: its panel is the plan, Spec and Tasks, and its
// commit Commit plan, which commits at once and shows as a row of the conversation with its steps.
// `/projects/<project>/chats/<key>` is a task's latest planning run (a session task's page opens on it); once that run
// ended, a draft keeps its composer, Send resuming it (`PlanEnded`). A task with no planning run, or a tracker task
// whose draft was discarded, opens its empty chat (`TaskFirstMessage`): Send starts its run.
// `/projects/<project>/chats/new` is a new chat before its first message: nothing exists until Send creates the
// session task and opens its chat. The navigation's `message` (`HistoryState`: the red default branch's Plan) prefills
// it, editable, and prepares its session as it opens.

type Task = Schemas["TaskDetail"];
type Session = Schemas["SessionStatus"];

/** The task's latest planning run (trigger `plan`). */
function planningRun(task: Task) {
  return task.runs
    .filter((run) => run.trigger === "plan")
    .sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))[0];
}

/** Whether the task's chat has not started: no planning run, or a tracker task's draft discarded since. */
function opensEmpty(task: Task): boolean {
  const latest = planningRun(task);
  if (latest === undefined) return true;
  return !isSessionTaskKey(task.key) && latest.status === "finished" && isDiscarded(latest);
}

function Planning({ project, task }: { project: string; task: Task }) {
  const latest = planningRun(task);
  // the run a message to the draft started, shown at once: the task, which names its runs, is slower to read again
  const [started, setStarted] = useState<string>();
  // rendered before the start's refetch: the run's reads go first, and the ended run's are not made again
  const show = (runId: string) => {
    flushSync(() => {
      setStarted(runId);
    });
  };
  const ahead = started !== undefined && !task.runs.some((run) => run.id === started);
  const model = useSession(ahead ? started : latest?.id, ahead ? "queued" : latest?.status, true);
  const { run, live, waiting, stale } = model;
  const commit = useCommitPlan(model.runId);
  const [tab, setTab] = useState<PlanTab>("tasks");

  // the live session's proposal, else the one stored on the run (an ended session reopens where it stopped)
  const proposal = asProposal(live?.output) ?? asProposal(outputData(run, "proposal"));
  const changes = latestChanges(run);
  const failed = live?.commit_error != null; // Try again commits the same plan; Commit plan waits for a new one
  const ready = waiting && live?.can_commit === true && !stale && !failed;
  const taskCount = proposal ? proposal.create.length + proposal.edit.length : 0;
  const written = asApplied(live?.applied) ?? asApplied(outputData(run, "tasks"));
  const answer = useAnswer(project, task.key, model.runId, proposal, changes.length);
  const answerWhy =
    !waiting || stale
      ? "The planner is working: wait for its answer"
      : model.asked.length > 0
        ? ANSWER_FIRST
        : undefined;
  return (
    <SessionView
      project={project}
      title={task.title}
      crumbs={<TaskCrumbs project={project} taskKey={task.key} />}
      model={model}
      opening={isSessionTaskKey(task.key) ? task.body : undefined}
      placeholder={placeholder(live, ready || failed)}
      sendPrimary={
        (!ready || answer.commitWhy !== undefined) && !(answer.alone && answerWhy === undefined)
      }
      discardKey={task.key}
      onPaused={() => {
        setTab("tasks");
      }}
      actions={{
        onRetry: () => {
          if (answer.commitWhy === undefined) commit.mutate();
        },
        retrying: commit.isPending || answer.storing,
        refused: commit.error?.message,
        detail: {
          tasks: <CreatedTasks project={project} proposal={proposal} written={written} />,
        },
      }}
      tail={<AnswerRow request={answer.request} onRetry={answer.send} />}
      commit={
        answer.alone ? (
          <AnswerButton
            answer={answer.alone}
            instructions={answer.instructions}
            why={answerWhy}
            request={answer.request}
          />
        ) : (
          <CommitButton
            why={commitWhy(live, { ready, agent: "planner" }) ?? answer.commitWhy}
            count={`${String(changes.length)} + ${String(taskCount)}`}
            label={onlyUpdates(proposal, task.key, changes.length) ? "Update task" : undefined}
            pending={commit.isPending}
            onCommit={() => {
              commit.mutate();
            }}
          />
        )
      }
      ended={
        <PlanEnded
          project={project}
          task={task}
          run={run}
          asked={model.asked}
          reading={model.reading}
          onStarted={show}
        />
      }
      panelName={answer.alone && "Answer"}
      panelCount={answer.alone ? undefined : changes.length + taskCount}
      panel={
        <Plan
          project={project}
          runId={model.runId}
          sessionKey={task.key}
          tab={tab}
          onTabChange={setTab}
          changes={changes}
          proposal={proposal}
          written={written}
          editable={waiting && !stale}
          live={model.going ? live?.state === "thinking" : undefined}
          onAsk={model.append}
          answer={
            proposal?.answer && (
              <AnswerSection
                answer={proposal.answer}
                instructions={answer.instructions}
                editable={model.going && waiting && !stale && !answer.request.isSuccess}
                error={answer.storeError}
                onChange={answer.setInstructions}
                onDone={answer.store}
              />
            )
          }
        />
      }
    />
  );
}

/** What the field says, by where the session stands (the composer's text, docs/spec/ui-chats.md). */
function placeholder(live: Session | undefined, complete: boolean): string {
  if (live?.state === "committing") return "Ask for a follow-up…";
  return complete ? "Ask for a change to the plan…" : "Message the planner…";
}

/** A planning chat (`/projects/<project>/chats/<key>`): the task's latest planning session, or its empty chat. */
export function PlanningChat({ project, taskKey }: { project: string; taskKey: string }) {
  const task = useTask(project, taskKey);
  return (
    <SessionVariantContext value="planning">
      {task.isPending && <Loading label="Loading the planning session…" size="page" />}
      {task.isError && (
        <div className={cn("py-6", PAGE_CLASSES.wide)}>
          <ErrorState
            message={`Could not load ${taskKey}`}
            error={task.error}
            onRetry={() => void task.refetch()}
          />
        </div>
      )}
      {task.data &&
        (opensEmpty(task.data) ? (
          <TaskFirstMessage project={project} task={task.data} />
        ) : (
          <Planning project={project} task={task.data} />
        ))}
    </SessionVariantContext>
  );
}

/** A new chat before its first message (New chat, New task): Send creates the session task and opens its chat. */
export function NewPlanningChat({ project }: { project: string }) {
  const navigate = useNavigate();
  const create = useNewTask(project, (started) => {
    void navigate({
      to: "/projects/$project/chats/$key",
      params: { project, key: started.key },
    });
  });
  const prefill = useLocation({ select: ({ state }) => state.message });
  const readOnly = useReadOnly();
  const [composing, setComposing] = useState(prefill ?? "");
  const [tab, setTab] = useState<PlanTab>("tasks");
  const choices = useQuery(newChatChoicesQuery(project));
  const [picked, setPicked] = useState<string>(); // a new chat starts on the default, never the last pick
  const type = usePrepareOnType(project, { chat: "plan" }, setComposing);
  // a prefilled message shows what the chat is for: its session is prepared at once
  usePrepareOnOpen(project, { chat: "plan" }, prefill !== undefined && !readOnly);
  return (
    <SessionVariantContext value="planning">
      <FirstMessage
        picker={{ choices: choices.data, picked, onPick: setPicked }}
        project={project}
        title="New chat"
        crumbs={<TaskCrumbs project={project} taskKey={undefined} />}
        value={composing}
        max={LIMITS.SessionIn.message}
        onChange={type}
        onSend={(text) => {
          create.mutate({ message: text, choice: picked });
        }}
        pending={create.isPending}
        error={create.error}
        empty={
          <Empty title={`What should ${project} do?`} sketch="cups" size="section">
            Tell me what&apos;s on your mind.
          </Empty>
        }
        placeholder="Message the planner…"
        commit={
          <CommitButton why={notComplete("planner")} count={undefined} onCommit={() => undefined} />
        }
        panel={
          <Plan
            project={project}
            runId=""
            sessionKey=""
            tab={tab}
            onTabChange={setTab}
            changes={[]}
            proposal={undefined}
            written={undefined}
            editable={false}
            live={undefined}
            onAsk={setComposing}
          />
        }
        panelCount={0}
      />
    </SessionVariantContext>
  );
}
