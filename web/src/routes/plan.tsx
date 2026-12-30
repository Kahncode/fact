import { useState } from "react";
import { flushSync } from "react-dom";

import type { Schemas } from "@/api/client";
import { useCommitPlan } from "@/api/planning-queries";
import { isSaid, useStartedChat, type StartedChat } from "@/api/started-chats";
import { useTask } from "@/api/task-queries";
import { TaskCrumbs } from "@/components/plan/plan-header";
import type { PlanTab } from "@/components/plan/plan-panel";
import { CreatedTasks, PlanEnded } from "@/components/plan/planning-parts";
import { Plan } from "@/components/plan/planning-panel";
import { CommitButton } from "@/components/plan/session-actions";
import {
  AnswerButton,
  AnswerRow,
  AnswerSection,
  TaskAnswerPanel,
} from "@/components/plan/task-answer";
import { useAnswer } from "@/components/plan/use-answer";
import { HeldRow } from "@/components/plan/held-row";
import { SessionView } from "@/components/plan/session-view";
import { TaskFirstMessage } from "@/components/plan/task-first-message";
import { useSession } from "@/components/plan/use-session";
import { ErrorState, Loading } from "@/components/states";
import { ANSWER_FIRST } from "@/lib/chat-questions";
import { commitWhy } from "@/lib/commit-why";
import { useNarrow } from "@/lib/narrow";
import { PAGE_CLASSES } from "@/lib/page";
import { latestChanges } from "@/lib/plan-changes";
import { isDiscarded, isSettled } from "@/lib/planning-draft";
import { asApplied, asProposal, onlyUpdates } from "@/lib/proposal";
import { outputData } from "@/lib/session-outputs";
import { SessionVariantContext } from "@/lib/session-variant";
import { startedTask } from "@/lib/started-task";
import { isSessionTaskKey } from "@/lib/task-key";
import { cn } from "@/lib/utils";

// The planning chat (docs/spec/ui-chats.md, Planning view), the session page's planning variant
// (`SessionView`, shared with AI edit's), opened beside the Chats list: its panel is the plan, Spec and Tasks, and its
// commit Commit plan, which commits at once and shows as a row of the conversation with its steps.
// `/projects/<project>/chats/<key>` is a task's latest planning run (a session task's page opens on it); once that run
// ended, a draft keeps its composer, Send resuming it (`PlanEnded`). A task with no planning run, or a tracker task
// whose draft was discarded, opens its chat not started (`TaskFirstMessage`): Send starts its run. One just started
// shows its run and message at once (`useStartedChat`), before the task, which names its runs, is read.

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

function Planning({
  project,
  task,
  first,
}: {
  project: string;
  task: Task;
  /** The first message that just started its run. */
  first: StartedChat | undefined;
}) {
  const latest = planningRun(task);
  // the run a message to the draft started, shown at once: the task, which names its runs, is slower to read again
  const [started, setStarted] = useState(first?.runId);
  // rendered before the start's refetch: the run's reads go first, and the ended run's are not made again
  const show = (runId: string) => {
    flushSync(() => {
      setStarted(runId);
    });
  };
  const ahead = started !== undefined && !task.runs.some((run) => run.id === started);
  const model = useSession(
    project,
    ahead ? started : latest?.id,
    ahead ? "queued" : latest?.status,
    true,
    first,
  );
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
  const answer = useAnswer(
    project,
    task.key,
    model.runId,
    proposal,
    changes.length,
    waiting && !stale,
  );
  const narrow = useNarrow();
  const answerWhy =
    model.going && (!waiting || stale)
      ? "The planner is working: wait for its answer"
      : model.asked.length > 0
        ? ANSWER_FIRST
        : undefined;
  const answerButton = (size?: "sm") =>
    answer.alone && (
      <AnswerButton
        answer={answer.alone}
        instructions={answer.instructions}
        why={answerWhy}
        request={answer.request}
        size={size}
      />
    );
  // an answered or discarded chat's answer is history; a draft's may still be edited and sent
  const answerEditable =
    (model.going ? waiting && !stale : !isSettled(run)) && !answer.request.isSuccess;
  // a held task's chat shows its panel and Commit plan once it has a plan or an answer to propose
  const bare =
    task.state === "needs_human" &&
    !proposal?.answer &&
    changes.length === 0 &&
    taskCount === 0 &&
    written === undefined;
  return (
    <SessionView
      project={project}
      title={task.title}
      crumbs={<TaskCrumbs project={project} taskKey={task.key} />}
      model={model}
      lead={<HeldRow task={task} />}
      opening={
        isSessionTaskKey(task.key) && task.body
          ? { body: task.body, author: task.body_author ?? undefined }
          : undefined
      }
      placeholder={placeholder(live, ready || failed)}
      sendPrimary={
        bare ||
        ((!ready || answer.commitWhy !== undefined) && !(answer.alone && answerWhy === undefined))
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
          answerButton()
        ) : bare ? undefined : (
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
          answer={answerButton()}
        />
      }
      panelName={answer.alone && "Answer"}
      panelCount={answer.alone ? undefined : changes.length + taskCount}
      panel={
        bare ? undefined : answer.alone ? (
          <TaskAnswerPanel
            answer={answer.alone}
            stored={answer}
            editable={answerEditable}
            live={model.going ? live?.state === "thinking" : undefined}
            foot={narrow ? answerButton("sm") : undefined}
          />
        ) : (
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
                <AnswerSection answer={proposal.answer} stored={answer} editable={answerEditable} />
              )
            }
          />
        )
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
  const first = useStartedChat(taskKey);
  // one just started here shows at once, the same page taking the task once read
  const shown = task.data ?? (isSaid(first) ? startedTask(taskKey, first) : undefined);
  const unread = first !== undefined && shown?.runs.some((run) => run.id === first.runId) === false;
  return (
    <SessionVariantContext value="planning">
      {!shown && task.isPending && <Loading label="Loading the planning session…" size="page" />}
      {task.isError && (
        <div className={cn("py-6", PAGE_CLASSES.wide)}>
          <ErrorState
            message={`Could not load ${taskKey}`}
            error={task.error}
            onRetry={() => void task.refetch()}
          />
        </div>
      )}
      {shown &&
        (opensEmpty(shown) && !unread ? (
          <TaskFirstMessage project={project} task={shown} />
        ) : (
          <Planning project={project} task={shown} first={first} />
        ))}
    </SessionVariantContext>
  );
}
