import { Link } from "@tanstack/react-router";
import { useQuery } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { LIMITS } from "@/api/limits";
import { taskQuery, useReleaseTask } from "@/api/task-queries";
import { Icon } from "@/components/icons";
import { NeedsYouCard } from "@/components/needs-you/card";
import { DiscardPlan } from "@/components/needs-you/discard-plan";
import { HumanTaskCard } from "@/components/needs-you/human-task";
import { failedStep } from "@/components/needs-you/need";
import { HandoffNoteText } from "@/components/run/run-history";
import { NextRunInstructions } from "@/components/tasks/next-run-instructions";
import { OPEN_CHAT, TaskChatButton } from "@/components/tasks/task-chat-button";
import { TASK_WORDS } from "@/lib/answer-words";
import { overLimit } from "@/lib/limits";
import { chatHoldsPlan, chatStarted } from "@/lib/planning-draft";
import { sentence } from "@/lib/format";
import { isHumanTask } from "@/lib/task-labels";
import { Button } from "@/components/ui/button";

// A held task's card (it carries `fact:needs-human`), by its need (docs/spec/ui-inbox.md, Needs you
// card): held with no run (a person's task, a hold set by hand, untrusted text), it needs a person's action and is Done
// once they did it; held by a run's end (failed, needs_human, out of fixes, the failure cap), it needs an instruction:
// Reschedule, with the last run to open. Neither has Stop: no run is open but a chat's. Both release the hold
// (`POST .../release`), with the optional instructions for the task's next run written above their buttons (one card
// wherever it shows). Chat, the card's last action, is for a person who would rather discuss the task than do what it
// asks: it starts the task's chat, sending what the field holds, else its default message, or it gives the
// prompt for their own agent (`TaskChatButton`). A chat never releases the hold, so the card stays while it goes, its button reading Open chat once the chat started (its planning
// run open, or a draft), which opens it again. A failed run's card says why with its last failed step's
// `outputs.error`, in place of the handoff note: that is written for the next run's agent, and stays on the run's
// page. A run that ended `needs_human` from one of the
// framework's loops (`RunDetail.end`) says which stage ended it and how, and links to that step. A hold no run made
// says why with its notification's body (`fact.api.held_notifications`: an untrusted issue's says who and how to
// release it), else to do what the task says. A human task's (`type:human`) is its own card (`HumanTaskCard`). Done and
// Reschedule settle the task's open chat (docs/spec/planning-sessions.md, An answer): while it holds a plan, which they
// discard, they ask to confirm first, as a human task's Done and Drop do.

type RunEnd = Schemas["RunEnd"];
type EndedRun = Pick<Schemas["RunDetail"], "end" | "manifest" | "outcome" | "steps">;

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
  if (end.cause === "code_error") return "met an error in the workflow's code.";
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

/** A failed run's last failed step and why it failed, when it says (`outputs.error`). */
function failureOf(run: EndedRun | undefined) {
  if (run?.outcome !== "failed") return undefined;
  const step = failedStep(run);
  const error = step?.outputs?.error;
  return step && typeof error === "string" && error ? { error, stepId: step.id } : undefined;
}

/** Why the task is held, in words, for its chat's prompt. */
function heldWhy(
  end: RunEnd | null | undefined,
  body: string | undefined,
  reason: string | undefined,
) {
  if (end) return `The run's stage ${end.stage} ${endedHow(end)}`;
  return body?.trim() ? body : (reason ?? DO_THE_TASK);
}

export function HeldCard({
  project,
  taskKey,
  runId,
  reason,
  body,
  showRun = true,
  handoffNote,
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
  /** The note its run's end left for the next run, shown on the card unless the run's error is. */
  handoffNote?: string | null | undefined;
  /** The run that held it, once loaded: its `end` says which stage ended it and how. */
  run?: EndedRun | undefined;
}) {
  const release = useReleaseTask(project);
  // the task as its page or the inbox's item already loads it, never fetched here: a human task's hold is its own card
  const task = useQuery({ ...taskQuery(project, taskKey), enabled: false });
  const [instructions, setInstructions] = useState("");
  const [confirming, setConfirming] = useState<string>();
  const send = () => {
    release.mutate(
      { key: taskKey, instructions: instructions.trim() },
      {
        onSettled: () => {
          setConfirming(undefined);
        },
      },
    );
  };
  // an answer settles the task's chat: a plan it holds is discarded, so the person confirms first
  const holdsPlan = task.data ? chatHoldsPlan(task.data) : false;
  const answer = (label: string) => () => {
    if (holdsPlan) setConfirming(label);
    else send();
  };
  const onRelease = answer(TASK_WORDS.done.label);
  const confirm = confirming && (
    <DiscardPlan
      action={confirming}
      pending={release.isPending}
      onConfirm={send}
      onCancel={() => {
        setConfirming(undefined);
      }}
    />
  );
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
  const started = task.data ? chatStarted(task.data) : false;
  const chatButton = (
    <TaskChatButton
      project={project}
      taskKey={taskKey}
      label={started ? OPEN_CHAT : "Chat"}
      size="sm"
      held={heldWhy(run?.end, body, reason)}
      typed={instructions}
    />
  );
  if (!runId && task.data && isHumanTask(task.data)) {
    return (
      <HumanTaskCard
        project={project}
        taskKey={taskKey}
        reason={body?.trim() ? body : DO_THE_TASK}
        holdsPlan={holdsPlan}
        chatButton={chatButton}
      />
    );
  }
  if (!runId) {
    return (
      <NeedsYouCard
        reason={body?.trim() ? body : DO_THE_TASK}
        body={field}
        error={release.error}
        chat={chatButton}
      >
        <Button writes size="sm" disabled={blocked} pending={release.isPending} onClick={onRelease}>
          <Icon name={TASK_WORDS.done.icon} />
          {TASK_WORDS.done.label}
        </Button>
        {confirm}
      </NeedsYouCard>
    );
  }
  const ended = run?.end ? stageEnd({ ...run, end: run.end }) : undefined;
  const failure = failureOf(run);
  const stepId = failure?.stepId ?? ended?.stepId;
  const links = (showRun || stepId) && (
    <>
      {showRun && (
        <Button size="sm" variant="secondary" asChild>
          <Link to="/projects/$project/runs/$runId" params={{ project, runId }}>
            <Icon name="runs" />
            Open the last run
          </Link>
        </Button>
      )}
      {stepId && (
        <Button size="sm" variant="secondary" asChild>
          <Link
            to="/projects/$project/runs/$runId"
            params={{ project, runId }}
            search={{ step: stepId }}
          >
            <Icon name="failed" />
            Open the step
          </Link>
        </Button>
      )}
    </>
  );
  return (
    <NeedsYouCard
      reason={ended?.reason ?? `${sentence(reason ?? "the last run ended and the task is held")}.`}
      body={
        <>
          {failure ? (
            <p className="reading wrap-anywhere whitespace-pre-wrap">{failure.error}</p>
          ) : (
            handoffNote && <HandoffNoteText note={handoffNote} />
          )}
          {field}
        </>
      }
      error={release.error}
      more={links}
      chat={chatButton}
    >
      <Button
        writes
        size="sm"
        disabled={blocked}
        pending={release.isPending}
        onClick={answer(TASK_WORDS.reschedule.label)}
      >
        <Icon name={TASK_WORDS.reschedule.icon} />
        {TASK_WORDS.reschedule.label}
      </Button>
      {confirm}
    </NeedsYouCard>
  );
}
