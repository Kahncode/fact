import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { useState, type ReactNode } from "react";

import { runChoicesQuery } from "@/api/chat-choice-queries";
import type { Schemas } from "@/api/client";
import { usePlanTask } from "@/api/planning-queries";
import { usePrepareOnType } from "@/api/prepare-queries";
import { LIMITS } from "@/api/limits";
import { Icon } from "@/components/icons";
import { Composer } from "@/components/plan/composer";
import { ModelPicker } from "@/components/plan/model-picker";
import { DiscardButton } from "@/components/plan/session-actions";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { KeyValue, type KeyValueRow } from "@/components/ui/key-value";
import { NEW_CHAT } from "@/lib/chats";
import { hasDraft, isDiscarded, planLabel } from "@/lib/planning-draft";
import { asApplied } from "@/lib/proposal";
import { outputData, plural } from "@/lib/session-outputs";

// The planning variant of the session page (docs/spec/ui-chats.md, Planning view): its words around
// the shared parts, the guide above the composer and, once the run ended, what takes the composer's place.

type Task = Schemas["TaskDetail"];
type Run = Schemas["RunDetail"];
type Session = Schemas["SessionStatus"];

/** The callout above the composer: where the session stands and what the person can do. */
export function PlanGuide({
  session,
  ready,
  refused,
  rows,
}: {
  session: Session | undefined;
  ready: boolean;
  /** Why the API refused the last Commit plan. */
  refused: string | undefined;
  /** What the commit writes (`commitRows`), shown once the plan is complete. */
  rows: KeyValueRow[];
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
  if (ready && refused) {
    return (
      <Callout tone="error" role="alert">
        <b>Could not commit:</b> {refused} Commit plan again to retry.
      </Callout>
    );
  }
  if (ready) {
    return (
      <Callout tone="success">
        <b>The plan is complete.</b> Look it over on the right, ask for changes, or commit.
        <KeyValue label="What the commit writes" rows={rows} className="mt-1" />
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
        <b>Discarded.</b> The conversation stays; {planLabel(task)} starts a new session afresh.
      </>
    );
  }
  if (hasDraft(task)) {
    return (
      <>
        <b>Draft saved.</b> The proposal, the conversation, the spec changes and the planner&apos;s
        session are kept: your message picks it up where it stopped.
      </>
    );
  }
  return (
    <>
      <b>This session ended</b> ({run.outcome ?? "finished"}). {planLabel(task)} starts a new one.
    </>
  );
}

/** A draft's composer: Send resumes it, the message the new run's first prompt; Discard draft beside it. */
function DraftComposer({ project, task, run }: { project: string; task: Task; run: Run }) {
  const plan = usePlanTask(project);
  const [composing, setComposing] = useState("");
  const choices = useQuery(runChoicesQuery(run.id)); // the draft's pick: it resumes on it
  const [picked, setPicked] = useState<string>();
  const type = usePrepareOnType(project, { chat: "plan", taskKey: task.key }, setComposing);
  return (
    <Composer
      project={project}
      guide={<Callout>{endedWords(task, run, undefined)}</Callout>}
      value={composing}
      max={LIMITS.PlanIn.message}
      onChange={type}
      onSend={(text) => {
        plan.mutate(
          { key: task.key, message: text, choice: picked },
          {
            onSuccess: () => {
              setComposing("");
            },
          },
        );
      }}
      canSend
      sending={plan.isPending}
      sendPrimary
      placeholder="Answer the planner…"
      error={
        plan.error && (
          <Callout tone="error" role="alert">
            Could not resume the session: {plan.error.message}
          </Callout>
        )
      }
      before={
        <>
          <DiscardButton project={project} taskKey={task.key} label="Discard draft" />
          <ModelPicker choices={choices.data} picked={picked} onPick={setPicked} />
        </>
      }
    />
  );
}

/**
 * The composer's place once the session ended (or before a task's first one: Plan): while the task holds a draft, the
 * composer stays, Send resuming it with Discard draft beside it; Continue and New task after a commit; else Plan.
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
  if (run !== undefined && !committed && hasDraft(task)) {
    return <DraftComposer project={project} task={task} run={run} />;
  }
  const start = (
    <Button
      writes
      pending={plan.isPending}
      onClick={() => {
        plan.mutate(
          { key: task.key },
          {
            onSuccess: (started) => {
              // on a committed session, a new session task holds the new session
              if (started.key !== task.key) {
                void navigate({
                  to: "/projects/$project/chats/$key",
                  params: { project, key: started.key },
                });
              }
            },
          },
        );
      }}
    >
      <Icon name="ai" />
      {committed ? "Continue" : planLabel(task)}
    </Button>
  );
  return (
    <div className="flex flex-col gap-2 border-t pt-3">
      <Callout
        tone={committed ? "success" : "neutral"}
        actions={
          <>
            {committed && (
              <Button variant="secondary" asChild>
                <Link to="/projects/$project/chats/$key" params={{ project, key: NEW_CHAT }}>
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
