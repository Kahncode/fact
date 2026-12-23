import { Link } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { LIMITS } from "@/api/limits";
import { isHuman, taskQuery, useReleaseTask } from "@/api/task-queries";
import { Icon } from "@/components/icons";
import { NeedsYouCard } from "@/components/needs-you/card";
import { HumanTaskCard } from "@/components/needs-you/human-task";
import { HandoffNoteText } from "@/components/run/run-history";
import { NextRunInstructions } from "@/components/tasks/next-run-instructions";
import { usePlan } from "@/components/tasks/use-plan";
import { overLimit } from "@/lib/limits";
import { holdsDraft, lastRun } from "@/lib/planning-draft";
import { sentence } from "@/lib/format";
import { Button } from "@/components/ui/button";

// A held task's card (it carries `fact:needs-human`), by its need (docs/spec/ui-inbox.md, Needs you
// card): held with no run (a person's task, a hold set by hand, untrusted text), it needs a person's action and is Done
// once they did it; held by a run's end (failed, needs_human, out of fixes, the failure cap), it needs an instruction:
// Reschedule, with the last run to open. Neither has Stop: no run is open but a chat's. Both release the hold
// (`POST .../release`), with the optional instructions for the task's next run written above their buttons (one card
// wherever it shows). Chat, the card's last action, is for a person who would rather discuss the task than do what it
// asks: a chat never releases the hold, so the card stays while it goes, its button reading Open chat once the chat
// started (its planning run open, or a draft), which opens it again. A run that ended `needs_human` from one of the
// framework's loops (`RunDetail.end`) says which stage ended it and how, and links to that step. A hold no run made
// says why with its notification's body (`fact.api.held_notifications`: an untrusted issue's says who and how to
// release it), else to do what the task says. A human task's (`type:human`) is its own card (`HumanTaskCard`).

type RunEnd = Schemas["RunEnd"];
type EndedRun = Pick<Schemas["RunDetail"], "end" | "manifest" | "steps">;

const DO_THE_TASK = "Do what the task says, then choose Done.";

// Stage-neutral: the limit counts fix sessions for CI and checks, resolve sessions for conflicts, and base merges for
// `sync_base`, so the line says only that the stage still did not pass after that many.
function attempts(limit: number): string {
  return limit === 1 ? "1 attempt" : `${String(limit)} attempts`;
}

/** Why the run's stage ended it, as the card's sentence after the stage's label. */
function endedHow(end: RunEnd): string {
  if (end.cause === "timed_out") return "timed out.";
  if (end.cause === "not_passed") return "did not pass.";
  return end.limit == null
    ? "ran out of attempts."
    : `still not passing after ${attempts(end.limit)}.`;
}

/** The reason line of a run its stage ended, and the step it links to (that attempt, else the stage's last). */
function stageEnd(run: EndedRun & { end: RunEnd }): {
  reason: ReactNode;
  stepId: string | undefined;
} {
  const { end } = run;
  const label = run.manifest?.find((stage) => stage.id === end.stage)?.label ?? end.stage;
  const ofStage = run.steps.filter((step) => step.stage_id === end.stage);
  const step = ofStage.find((candidate) => candidate.attempt === end.attempt) ?? ofStage.at(-1);
  const reason = (
    <>
      <strong className="font-semibold">{label}</strong> {endedHow(end)}
    </>
  );
  return { reason, stepId: step?.id };
}

/** Whether the task's chat started: its last run is a planning run, open or holding a draft. */
function chatStarted(task: Schemas["TaskDetail"]): boolean {
  const last = lastRun(task.runs);
  return last?.trigger === "plan" && (last.status !== "finished" || holdsDraft(last));
}

export function HeldCard({
  project,
  taskKey,
  runId,
  reason,
  body,
  showRun = true,
  handoffRef,
  run,
}: {
  project: string;
  taskKey: string;
  /** The run that held it; none when a human or the planner did. */
  runId: string | null | undefined;
  reason: string | undefined;
  /** Why a hold no run made holds the task (its notification's body); none says to do what the task says. */
  body?: string | undefined;
  /** Open the last run, unless this is its page. */
  showRun?: boolean;
  /** The note its run's stop left for the next run, shown on the card. */
  handoffRef?: string | null | undefined;
  /** The run that held it, once loaded: its `end` says which stage ended it and how. */
  run?: EndedRun | undefined;
}) {
  const release = useReleaseTask(project);
  const { plan, start } = usePlan(project);
  // the task as its page or the inbox's item already loads it, never fetched here: a human task's hold is its own card
  const task = useQuery({ ...taskQuery(project, taskKey), enabled: false });
  const [instructions, setInstructions] = useState("");
  const onRelease = () => {
    release.mutate({ key: taskKey, instructions: instructions.trim() });
  };
  const max = LIMITS.ReleaseIn.instructions;
  const field = (
    <NextRunInstructions
      value={instructions}
      max={max}
      onChange={setInstructions}
      label="Instructions (optional)"
    />
  );
  const blocked = overLimit(instructions, max);
  const error = (release.error ?? plan.error)?.message;
  const started = task.data ? chatStarted(task.data) : false;
  const chatButton = (
    <Button
      writes
      size="sm"
      variant="secondary"
      pending={plan.isPending}
      onClick={() => {
        start(taskKey, started);
      }}
    >
      <Icon name="ai" />
      {started ? "Open chat" : "Chat"}
    </Button>
  );
  if (!runId && task.data && isHuman(task.data)) {
    return (
      <HumanTaskCard
        project={project}
        taskKey={taskKey}
        reason={body?.trim() ? body : DO_THE_TASK}
        chatButton={chatButton}
        error={plan.error?.message}
      />
    );
  }
  if (!runId) {
    return (
      <NeedsYouCard reason={body?.trim() ? body : DO_THE_TASK} body={field} error={error}>
        <Button writes size="sm" disabled={blocked} pending={release.isPending} onClick={onRelease}>
          <Icon name="done" />
          Done
        </Button>
        {chatButton}
      </NeedsYouCard>
    );
  }
  const ended = run?.end ? stageEnd({ ...run, end: run.end }) : undefined;
  return (
    <NeedsYouCard
      reason={ended?.reason ?? `${sentence(reason ?? "its last run ended and the task is held")}.`}
      body={
        <>
          {handoffRef && <HandoffNoteText noteRef={handoffRef} />}
          {field}
        </>
      }
      error={error}
    >
      <Button writes size="sm" disabled={blocked} pending={release.isPending} onClick={onRelease}>
        <Icon name="retry" />
        Reschedule
      </Button>
      {showRun && (
        <Button size="sm" variant="secondary" asChild>
          <Link to="/projects/$project/runs/$runId" params={{ project, runId }}>
            <Icon name="runs" />
            Open the last run
          </Link>
        </Button>
      )}
      {ended?.stepId && (
        <Button size="sm" variant="secondary" asChild>
          <Link
            to="/projects/$project/runs/$runId"
            params={{ project, runId }}
            search={{ step: ended.stepId }}
          >
            <Icon name="failed" />
            Open the step
          </Link>
        </Button>
      )}
      {chatButton}
    </NeedsYouCard>
  );
}
