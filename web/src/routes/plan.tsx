import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";
import { useState } from "react";

import { newChatChoicesQuery } from "@/api/chat-choice-queries";
import type { Schemas } from "@/api/client";
import { LIMITS } from "@/api/limits";
import { useCommitPlan, useNewTask } from "@/api/planning-queries";
import { usePrepareOnType } from "@/api/prepare-queries";
import { useTask } from "@/api/task-queries";
import { TaskCrumbs } from "@/components/plan/plan-header";
import { PlanPanel, PlanTabs, type PlanTab } from "@/components/plan/plan-panel";
import { CreatedTasks, PlanEnded } from "@/components/plan/planning-parts";
import { ProposalTasks } from "@/components/plan/proposal-tasks";
import { CommitButton } from "@/components/plan/session-actions";
import { ModelPicker } from "@/components/plan/model-picker";
import { FirstMessage, SessionView } from "@/components/plan/session-view";
import { SpecChanges } from "@/components/plan/spec-changes";
import { useSession } from "@/components/plan/use-session";
import { Empty, ErrorState, Loading } from "@/components/states";
import { PAGE_CLASSES } from "@/lib/page";
import { latestChanges, type FileChange } from "@/lib/plan-changes";
import { asApplied, asProposal, type Proposal } from "@/lib/proposal";
import { SAVING, outputData } from "@/lib/session-outputs";
import { SessionVariantContext } from "@/lib/session-variant";
import { isSessionTaskKey } from "@/lib/task-key";
import { cn } from "@/lib/utils";

// The planning chat (docs/spec/ui-chats.md, Planning view), the session page's planning variant
// (`SessionView`, shared with AI edit's), opened beside the Chats list: its panel is the plan, Spec and Tasks, and its
// commit Commit plan, which commits at once and shows as a row of the conversation with its steps.
// `/projects/<project>/chats/<key>` is a task's latest planning run (a session task's page opens on it); once that run
// ended, a draft keeps its composer, Send resuming it (`PlanEnded`).
// `/projects/<project>/chats/new` is a new chat before its first message: nothing exists until Send creates the
// session task and opens its chat.

type Task = Schemas["TaskDetail"];
type Session = Schemas["SessionStatus"];

const NOT_COMPLETE = "The planner has not finished its plan";

/** The task's latest planning run (trigger `plan`). */
function planningRun(task: Task) {
  return task.runs
    .filter((run) => run.trigger === "plan")
    .sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))[0];
}

/** Planning's panel: the plan in its Spec and Tasks tabs. */
function Plan({
  project,
  runId,
  sessionKey,
  tab,
  onTabChange,
  changes,
  proposal,
  written,
  editable,
  live,
  onAsk,
}: {
  project: string;
  runId: string;
  sessionKey: string;
  tab: PlanTab;
  onTabChange: (tab: PlanTab) => void;
  changes: FileChange[];
  proposal: Proposal | undefined;
  written: ReturnType<typeof asApplied>;
  editable: boolean;
  live: boolean | undefined;
  onAsk: (text: string) => void;
}) {
  const taskCount = proposal ? proposal.create.length + proposal.edit.length : 0;
  return (
    <PlanPanel
      label="Plan"
      head={
        <PlanTabs
          tab={tab}
          onTabChange={onTabChange}
          specCount={changes.length}
          taskCount={taskCount}
        />
      }
      live={live}
    >
      {tab === "spec" ? (
        <SpecChanges changes={changes} subject={proposal?.commit_title ?? undefined} />
      ) : (
        <ProposalTasks
          project={project}
          runId={runId}
          sessionKey={sessionKey}
          proposal={proposal}
          written={written}
          editable={editable}
          onAsk={onAsk}
        />
      )}
    </PlanPanel>
  );
}

function Planning({ project, task }: { project: string; task: Task }) {
  const latest = planningRun(task);
  const model = useSession(latest?.id, latest?.status, undefined, true);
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
  return (
    <SessionView
      project={project}
      title={task.title}
      crumbs={<TaskCrumbs project={project} taskKey={task.key} />}
      model={model}
      opening={isSessionTaskKey(task.key) ? task.body : undefined}
      placeholder={placeholder(live, ready || failed)}
      sendPrimary={!ready}
      discardKey={task.key}
      onPaused={() => {
        setTab("tasks");
      }}
      actions={{
        onRetry: () => {
          commit.mutate();
        },
        retrying: commit.isPending,
        refused: commit.error?.message,
        detail: {
          tasks: <CreatedTasks project={project} proposal={proposal} written={written} />,
        },
      }}
      commit={
        <CommitButton
          why={commitWhy(live, waiting, ready)}
          count={`${String(changes.length)} + ${String(taskCount)}`}
          pending={commit.isPending}
          onCommit={() => {
            commit.mutate();
          }}
        />
      }
      ended={<PlanEnded project={project} task={task} run={run} />}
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

/** Why Commit plan is off, or undefined when the plan may be committed. */
function commitWhy(
  live: Session | undefined,
  waiting: boolean,
  ready: boolean,
): string | undefined {
  if (!live) return NOT_COMPLETE;
  if (live.state === "committing") return "The plan is being committed";
  if (!waiting) return "The planner is working: wait for its answer";
  if (ready) return undefined;
  if (live.commit_error != null)
    return "The commit failed: Try again, or ask the planner for a change";
  return live.saving ? SAVING : NOT_COMPLETE;
}

/** A planning chat (`/projects/<project>/chats/<key>`): the task's latest planning session, or Plan before its first. */
export function PlanningChat({ project, taskKey }: { project: string; taskKey: string }) {
  const task = useTask(project, taskKey);
  return (
    <SessionVariantContext value="planning">
      {task.isPending && <Loading label="Loading the planning session…" size="page" />}
      {task.isError && (
        <div className={cn("py-6", PAGE_CLASSES.wide)}>
          <ErrorState message={`Could not load ${taskKey}.`} onRetry={() => void task.refetch()} />
        </div>
      )}
      {task.data && <Planning project={project} task={task.data} />}
    </SessionVariantContext>
  );
}

/** A new chat before its first message (New chat, New task): Send creates the session task and opens its chat. */
export function NewPlanningChat({ project }: { project: string }) {
  const create = useNewTask(project);
  const navigate = useNavigate();
  const [composing, setComposing] = useState("");
  const [tab, setTab] = useState<PlanTab>("tasks");
  const choices = useQuery(newChatChoicesQuery(project));
  const [picked, setPicked] = useState<string>(); // a new chat starts on the default, never the last pick
  const type = usePrepareOnType(project, { chat: "plan" }, setComposing);
  return (
    <SessionVariantContext value="planning">
      <FirstMessage
        picker={<ModelPicker choices={choices.data} picked={picked} onPick={setPicked} />}
        project={project}
        title="New chat"
        crumbs={<TaskCrumbs project={project} taskKey={undefined} />}
        value={composing}
        max={LIMITS.SessionIn.message}
        onChange={type}
        onSend={(text) => {
          create.mutate(
            { message: text, choice: picked },
            {
              onSuccess: (started) => {
                void navigate({
                  to: "/projects/$project/chats/$key",
                  params: { project, key: started.key },
                });
              },
            },
          );
        }}
        pending={create.isPending}
        error={create.error}
        empty={
          <Empty title={`What should ${project} do?`} sketch="cups" size="section">
            Tell me what&apos;s on your mind.
          </Empty>
        }
        placeholder="Message the planner…"
        commit={<CommitButton why={NOT_COMPLETE} count={undefined} onCommit={() => undefined} />}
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
      />
    </SessionVariantContext>
  );
}
