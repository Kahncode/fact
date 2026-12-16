import { useNavigate, useSearch } from "@tanstack/react-router";
import { useState } from "react";

import type { Schemas } from "@/api/client";
import { LIMITS } from "@/api/limits";
import { useCommitPlan, useNewTask } from "@/api/planning-queries";
import { useTask } from "@/api/task-queries";
import { CommitDialog } from "@/components/plan/commit-dialog";
import { TaskCrumbs } from "@/components/plan/plan-header";
import { PlanPanel, PlanTabs, type PlanTab } from "@/components/plan/plan-panel";
import { PlanEnded, PlanGuide } from "@/components/plan/planning-parts";
import { ProposalTasks } from "@/components/plan/proposal-tasks";
import { CommitButton } from "@/components/plan/session-actions";
import { FirstMessage, SessionView } from "@/components/plan/session-view";
import { SpecChanges } from "@/components/plan/spec-changes";
import { useSession } from "@/components/plan/use-session";
import { Callout } from "@/components/ui/callout";
import { Empty, ErrorState, Loading } from "@/components/states";
import { PAGE_CLASSES } from "@/lib/page";
import { latestChanges, type FileChange } from "@/lib/plan-changes";
import { asApplied, asProposal, type Proposal } from "@/lib/proposal";
import { outputData, planSummary } from "@/lib/session-outputs";
import { SessionVariantContext } from "@/lib/session-variant";
import { isSessionTaskKey } from "@/lib/task-key";
import { cn } from "@/lib/utils";

// The planning chat (docs/spec/11-ui-and-notifications.md, Planning view), the session page's planning variant
// (`SessionView`, shared with AI edit's), opened beside the Chats list: its panel is the plan, Spec and Tasks, and its
// commit Commit plan, through its dialog. `/projects/<project>/chats/<key>` is a task's latest planning run (a session
// task's page opens on it); once that run ended, a draft keeps its composer, Send resuming it (`PlanEnded`).
// `/projects/<project>/chats/new` is a new chat before its first message: nothing exists until Send creates the
// session task and opens its chat.

type Task = Schemas["TaskDetail"];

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
  committed,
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
  committed: boolean;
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
        <SpecChanges changes={changes} committed={committed} />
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
  const model = useSession(latest?.id, latest?.status);
  const { run, live, waiting, stale } = model;
  const commit = useCommitPlan(model.runId);
  const [tab, setTab] = useState<PlanTab>("tasks");
  const [reviewing, setReviewing] = useState(false);

  // the live session's proposal, else the one stored on the run (an ended session reopens where it stopped)
  const proposal = asProposal(live?.output) ?? asProposal(outputData(run, "proposal"));
  const changes = latestChanges(run);
  const ready = waiting && live?.can_commit === true && !stale;
  const taskCount = proposal ? proposal.create.length + proposal.edit.length : 0;
  const commitWhy = !live
    ? NOT_COMPLETE
    : live.state === "committing"
      ? "The plan is being committed"
      : !waiting
        ? "The planner is working: wait for its answer"
        : ready
          ? undefined
          : NOT_COMPLETE;
  return (
    <>
      <SessionView
        project={project}
        title={task.title}
        crumbs={<TaskCrumbs project={project} taskKey={task.key} />}
        model={model}
        opening={isSessionTaskKey(task.key) ? task.body : undefined}
        guide={<PlanGuide session={live} ready={ready} summary={planSummary(changes, proposal)} />}
        placeholder={ready ? "Ask for a change to the plan…" : "Answer the planner…"}
        sendPrimary={!ready}
        discardKey={task.key}
        onPaused={() => {
          setTab("tasks");
        }}
        commit={
          <CommitButton
            why={commitWhy}
            count={`${String(changes.length)} + ${String(taskCount)}`}
            onOpen={() => {
              setReviewing(true);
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
            written={asApplied(outputData(run, "tasks"))}
            committed={run?.outcome === "succeeded"}
            editable={waiting && !stale}
            live={model.going ? live?.state === "thinking" : undefined}
            onAsk={model.append}
          />
        }
      />
      {reviewing && model.going && proposal && (
        <CommitDialog
          taskKey={task.key}
          proposal={proposal}
          changes={changes}
          error={commit.error?.message ?? live?.commit_error}
          pending={commit.isPending || live?.state === "committing"}
          onCommit={() => {
            commit.mutate();
          }}
          onClose={() => {
            setReviewing(false);
          }}
        />
      )}
    </>
  );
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

/** A new chat before its first message (New chat, New task): Send creates the session task and opens its chat. `?message=` prefills it. */
export function NewPlanningChat({ project }: { project: string }) {
  const create = useNewTask(project);
  const navigate = useNavigate();
  const prefilled = useSearch({ strict: false, select: (search) => search.message });
  const [composing, setComposing] = useState(prefilled ?? "");
  const [tab, setTab] = useState<PlanTab>("tasks");
  return (
    <SessionVariantContext value="planning">
      <FirstMessage
        project={project}
        title="New chat"
        crumbs={<TaskCrumbs project={project} taskKey={undefined} />}
        value={composing}
        max={LIMITS.SessionIn.message}
        onChange={setComposing}
        onSend={(text) => {
          create.mutate(text, {
            onSuccess: (started) => {
              void navigate({
                to: "/projects/$project/chats/$key",
                params: { project, key: started.key },
              });
            },
          });
        }}
        pending={create.isPending}
        error={create.error}
        empty={
          <Empty title={`What should ${project} do?`} sketch="cups">
            Tell me what&apos;s on your mind.
          </Empty>
        }
        guide={
          <Callout>
            Your first message creates the task and starts the planner. Nothing exists before it.
          </Callout>
        }
        placeholder="An idea, a problem, a feature"
        commit={<CommitButton why={NOT_COMPLETE} count={undefined} onOpen={() => undefined} />}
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
            committed={false}
            editable={false}
            live={undefined}
            onAsk={setComposing}
          />
        }
      />
    </SessionVariantContext>
  );
}
