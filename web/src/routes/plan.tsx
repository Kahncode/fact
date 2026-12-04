import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { useRef, useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import {
  conversationQuery,
  sessionQuery,
  useCommitPlan,
  useNewTask,
  usePause,
  usePlanTask,
  useSendMessage,
} from "@/api/planning-queries";
import { runQuery } from "@/api/run-queries";
import { useTask } from "@/api/task-queries";
import { CommitDialog } from "@/components/plan/commit-dialog";
import { Composer } from "@/components/plan/composer";
import { Conversation } from "@/components/plan/conversation";
import { PlanHeader } from "@/components/plan/plan-header";
import { PlanLayout, PlanPanel, type PlanTab } from "@/components/plan/plan-panel";
import { ProposalTasks } from "@/components/plan/proposal-tasks";
import { CommitButton, DiscardButton, PauseButton } from "@/components/plan/session-actions";
import { SpecChanges } from "@/components/plan/spec-changes";
import { Icon } from "@/components/icons";
import { ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { PAGE_CLASSES } from "@/lib/page";
import { latestChanges, type FileChange } from "@/lib/plan-changes";
import { hasDraft, isDiscarded } from "@/lib/planning-draft";
import { asApplied, asProposal, type Proposal } from "@/lib/proposal";
import { isSessionTaskKey } from "@/lib/task-key";
import { cn } from "@/lib/utils";

// The planning page (docs/spec/11-ui-and-notifications.md, Planning view): a full-page conversation with the plan in a
// live side panel (Spec, Tasks) and every action docked beside Send (Discard, Pause, Send, Commit plan), each with its
// icon; the header holds no action. `/projects/<project>/tasks/<key>/plan` is a task's latest planning run (a session
// task's page opens on it); once that run ended, the draft's actions take the composer's place (`Ended`). `/projects/<project>/plan` is a new session before
// its first message: nothing exists until Send creates the session task and opens its page.

type Task = Schemas["TaskDetail"];
type Run = Schemas["RunDetail"];
type Session = Schemas["SessionStatus"];

const NOT_COMPLETE = "The planner has not finished its plan";
const MAIN = cn("flex flex-col gap-4 py-6 sm:py-8", PAGE_CLASSES.wide);

/** The task's latest planning run (trigger `plan`). */
function planningRun(task: Task) {
  return task.runs
    .filter((run) => run.trigger === "plan")
    .sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))[0];
}

function outputData(run: Run | undefined, type: string): unknown {
  return run?.outputs?.find((output) => output.output_type === type)?.data;
}

function plural(count: number, word: string): string {
  return `${String(count)} ${word}${count === 1 ? "" : "s"}`;
}

/** The plan in a few words: "1 spec file, 3 new tasks, 1 edited". */
function planSummary(changes: FileChange[], proposal: Proposal | undefined): string {
  return [
    changes.length > 0 ? plural(changes.length, "spec file") : "",
    proposal?.create.length
      ? `${String(proposal.create.length)} new task${proposal.create.length === 1 ? "" : "s"}`
      : "",
    proposal?.edit.length ? `${String(proposal.edit.length)} edited` : "",
  ]
    .filter(Boolean)
    .join(", ");
}

/** The callout above the composer: where the session stands and what the person can do. */
function Guide({
  session,
  ready,
  summary,
}: {
  session: Session | undefined;
  ready: boolean;
  summary: string;
}) {
  if (session?.commit_error) {
    return (
      <Callout tone="error" role="alert">
        <b>The commit failed:</b> {session.commit_error} Commit plan again to retry.
      </Callout>
    );
  }
  if (session?.conflict) {
    return (
      <Callout tone="attention">
        <b>Conflict with the default branch:</b> {session.conflict} The planner resolves it on its
        next turn.
      </Callout>
    );
  }
  if (ready) {
    return (
      <Callout tone="success">
        <b>The plan is complete{summary ? ":" : "."}</b> {summary && `${summary}. `}Look it over on
        the right, ask for changes, or commit.
      </Callout>
    );
  }
  if (session?.state === "committing") return <Callout>Committing the plan…</Callout>;
  if (session?.state !== "waiting") {
    return <Callout>The planner is working. Your message can go once it answers.</Callout>;
  }
  return (
    <Callout>
      The planner is still asking questions. Answer it, or Pause to come back later: the draft keeps
      everything.
    </Callout>
  );
}

/** The words above the draft's actions, by how the session ended. */
function endedWords(
  task: Task,
  run: Run | undefined,
  written: ReturnType<typeof asApplied>,
): ReactNode {
  if (!run) return "No planning session yet.";
  if (run.outcome === "succeeded") {
    return (
      <>
        <b>Committed.</b> The plan landed
        {written && ` and ${plural(Object.keys(written.created).length, "task")} were created`}.
        Continue starts a new session from this one.
      </>
    );
  }
  if (isDiscarded(run)) {
    return (
      <>
        <b>Discarded.</b> The conversation stays; Plan starts a new session afresh.
      </>
    );
  }
  if (hasDraft(task)) {
    return (
      <>
        <b>Draft saved.</b> The proposal, the conversation, the spec changes and the planner&apos;s
        session are kept: Resume planning picks it up where it stopped.
      </>
    );
  }
  return (
    <>
      <b>This session ended</b> ({run.outcome ?? "finished"}). Plan starts a new one.
    </>
  );
}

/**
 * The composer's place once the session ended (or before a task's first one: Plan): Resume planning and Discard draft
 * while the task holds a draft, Continue and New task after a commit, else Plan.
 */
function Ended({ project, task, run }: { project: string; task: Task; run: Run | undefined }) {
  const plan = usePlanTask(project);
  const navigate = useNavigate();
  const written = asApplied(outputData(run, "tasks"));
  const committed = run?.outcome === "succeeded";
  const draft = run !== undefined && !committed && hasDraft(task);
  const start = (
    <Button
      writes
      pending={plan.isPending}
      onClick={() => {
        plan.mutate(task.key, {
          onSuccess: (started) => {
            // on a committed session, a new session task holds the new session
            if (started.key !== task.key) {
              void navigate({
                to: "/projects/$project/tasks/$key/plan",
                params: { project, key: started.key },
              });
            }
          },
        });
      }}
    >
      <Icon name="ai" />
      {committed ? "Continue" : draft ? "Resume planning" : "Plan"}
    </Button>
  );
  return (
    <div className="flex flex-col gap-2 border-t pt-3">
      <Callout
        tone={committed ? "success" : "neutral"}
        actions={
          <>
            {draft && <DiscardButton project={project} taskKey={task.key} label="Discard draft" />}
            {committed && (
              <Button variant="secondary" asChild>
                <Link to="/projects/$project/plan" params={{ project }}>
                  <Icon name="add" />
                  New task
                </Link>
              </Button>
            )}
            {start}
          </>
        }
      >
        {endedWords(task, run, written)}
      </Callout>
      {plan.error && (
        <Callout tone="error" role="alert">
          Could not start the session: {plan.error.message}
        </Callout>
      )}
    </div>
  );
}

function Planning({ project, task }: { project: string; task: Task }) {
  const latest = planningRun(task);
  const runId = latest?.id ?? "";
  const run = useQuery({ ...runQuery(runId), enabled: latest !== undefined });
  const going = latest !== undefined && (run.data?.status ?? latest.status) !== "finished";
  const session = useQuery(sessionQuery(runId, going));
  const live = going ? session.data : undefined;
  const busy = live !== undefined && live.state !== "waiting";
  const conversation = useQuery({
    ...conversationQuery(runId, busy),
    enabled: latest !== undefined,
  });
  const send = useSendMessage(runId);
  const commit = useCommitPlan(runId);
  const pause = usePause(runId);
  const [tab, setTab] = useState<PlanTab>("tasks");
  const [composing, setComposing] = useState("");
  const [reviewing, setReviewing] = useState(false);
  const [sentAt, setSentAt] = useState(0);
  const field = useRef<HTMLTextAreaElement>(null);

  // the live session's proposal, else the one stored on the run (an ended session reopens where it stopped)
  const proposal = asProposal(live?.output) ?? asProposal(outputData(run.data, "proposal"));
  const written = asApplied(outputData(run.data, "tasks"));
  const changes = latestChanges(run.data);
  const waiting = live?.state === "waiting";
  // a message clears plan_complete: until the session is read again, the last read is stale
  const stale = session.dataUpdatedAt < sentAt || send.isPending;
  const ready = waiting && live.can_commit && !stale;
  const taskCount = proposal ? proposal.create.length + proposal.edit.length : 0;
  const actionError = send.error ?? pause.error;
  const append = (text: string) => {
    setComposing(composing.trim() ? `${composing.trimEnd()}\n${text}` : text);
    field.current?.focus();
  };
  const onSend = (text: string) => {
    setSentAt(Date.now()); // before the request: the session read after it answers is fresh again
    send.mutate(text, {
      onSuccess: () => {
        setComposing("");
      },
    });
  };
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
      <PlanHeader
        project={project}
        title={task.title}
        taskKey={task.key}
        run={run.data}
        session={live}
      />
      <PlanLayout
        conversation={
          <Conversation
            project={project}
            run={run.data}
            session={live}
            messages={conversation.data ?? []}
            opening={isSessionTaskKey(task.key) ? task.body : undefined}
            sending={send.isPending}
            onPick={append}
            onSend={onSend}
          />
        }
        composer={
          going ? (
            <Composer
              guide={
                <Guide session={live} ready={ready} summary={planSummary(changes, proposal)} />
              }
              value={composing}
              onChange={setComposing}
              onSend={onSend}
              canSend={waiting}
              sending={send.isPending}
              sendPrimary={!ready}
              placeholder={ready ? "Ask for a change to the plan…" : "Answer the planner…"}
              fieldRef={field}
              error={
                actionError && (
                  <Callout tone="error" role="alert">
                    {actionError.message}
                  </Callout>
                )
              }
              before={
                <>
                  <DiscardButton
                    project={project}
                    taskKey={task.key}
                    disabled={live?.state === "committing"}
                    why="The plan is being committed"
                  />
                  <PauseButton
                    disabled={!waiting}
                    why="The planner is working: pause once it answers"
                    pending={pause.isPending}
                    onPause={() => {
                      pause.mutate(undefined, {
                        onSuccess: () => {
                          setTab("tasks");
                        },
                      });
                    }}
                  />
                </>
              }
              after={
                <CommitButton
                  why={commitWhy}
                  count={`${String(changes.length)} + ${String(taskCount)}`}
                  onOpen={() => {
                    setReviewing(true);
                  }}
                />
              }
            />
          ) : (
            <Ended project={project} task={task} run={run.data} />
          )
        }
        panel={
          <PlanPanel
            tab={tab}
            onTabChange={setTab}
            specCount={changes.length}
            taskCount={taskCount}
            live={going ? live?.state === "thinking" : undefined}
          >
            {tab === "spec" ? (
              <SpecChanges changes={changes} committed={run.data?.outcome === "succeeded"} />
            ) : (
              <ProposalTasks
                project={project}
                runId={runId}
                sessionKey={task.key}
                proposal={proposal}
                written={written}
                editable={waiting && !stale}
                onAsk={append}
              />
            )}
          </PlanPanel>
        }
      />
      {reviewing && going && proposal && (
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

export function PlanPage({ project, taskKey }: { project: string; taskKey: string }) {
  const task = useTask(project, taskKey);
  return (
    <main className={MAIN}>
      {task.isPending && <Loading label="Loading the planning…" size="page" />}
      {task.isError && (
        <ErrorState message={`Could not load ${taskKey}.`} onRetry={() => void task.refetch()} />
      )}
      {task.data && <Planning project={project} task={task.data} />}
    </main>
  );
}

/** A new session before its first message: an empty page; Send creates the session task and opens its page. */
export function NewPlanPage({ project }: { project: string }) {
  const create = useNewTask(project);
  const navigate = useNavigate();
  const [composing, setComposing] = useState("");
  const [tab, setTab] = useState<PlanTab>("tasks");
  const before = "Nothing exists before your first message";
  return (
    <main className={MAIN}>
      <PlanHeader
        project={project}
        title="New task"
        taskKey={undefined}
        run={undefined}
        session={undefined}
      />
      <PlanLayout
        conversation={
          <Conversation
            project={project}
            run={undefined}
            session={undefined}
            messages={[]}
            sending={create.isPending}
            onPick={setComposing}
            onSend={setComposing}
            empty={
              <li className="max-w-[72ch] text-sm text-muted-foreground">
                What should {project} do? An idea, a problem, a feature: the planner reads the code,
                asks what it needs, and proposes the spec and the tasks.
              </li>
            }
          />
        }
        composer={
          <Composer
            guide={
              <Callout>
                Your first message creates the task and starts the planner. Nothing exists before
                it.
              </Callout>
            }
            value={composing}
            onChange={setComposing}
            onSend={(text) => {
              create.mutate(text, {
                onSuccess: (started) => {
                  void navigate({
                    to: "/projects/$project/tasks/$key/plan",
                    params: { project, key: started.key },
                  });
                },
              });
            }}
            canSend
            sending={create.isPending}
            sendPrimary
            placeholder="An idea, a problem, a feature"
            error={
              create.error && (
                <Callout tone="error" role="alert">
                  Could not start the session: {create.error.message}
                </Callout>
              )
            }
            before={
              <>
                <DiscardButton project={project} taskKey="" disabled why={before} />
                <PauseButton disabled why={before} pending={false} onPause={() => undefined} />
              </>
            }
            after={<CommitButton why={NOT_COMPLETE} count={undefined} onOpen={() => undefined} />}
          />
        }
        panel={
          <PlanPanel tab={tab} onTabChange={setTab} specCount={0} taskCount={0} live={undefined}>
            {tab === "spec" ? (
              <SpecChanges changes={[]} committed={false} />
            ) : (
              <ProposalTasks
                project={project}
                runId=""
                sessionKey=""
                proposal={undefined}
                written={undefined}
                editable={false}
                onAsk={setComposing}
              />
            )}
          </PlanPanel>
        }
      />
    </main>
  );
}
