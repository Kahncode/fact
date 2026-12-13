import { Link, useNavigate } from "@tanstack/react-router";
import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { usePlanTask } from "@/api/planning-queries";
import { Icon } from "@/components/icons";
import { DiscardButton } from "@/components/plan/session-actions";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { hasDraft, isDiscarded } from "@/lib/planning-draft";
import { asApplied } from "@/lib/proposal";
import { outputData, plural } from "@/lib/session-outputs";

// The planning variant of the session page (docs/spec/11-ui-and-notifications.md, Planning view): its words around
// the shared parts, the guide above the composer and, once the run ended, what takes the composer's place.

type Task = Schemas["TaskDetail"];
type Run = Schemas["RunDetail"];
type Session = Schemas["SessionStatus"];

/** The callout above the composer: where the session stands and what the person can do. */
export function PlanGuide({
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
  if (session?.state === "thinking") {
    return (
      <Callout>
        The planner is working. A message you send now waits in the conversation and goes next.
      </Callout>
    );
  }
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
export function PlanEnded({
  project,
  task,
  run,
}: {
  project: string;
  task: Task;
  run: Run | undefined;
}) {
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
