import { Link } from "@tanstack/react-router";
import { useState } from "react";

import { useReleaseTask } from "@/api/task-queries";
import { Icon } from "@/components/icons";
import { NeedsYouCard } from "@/components/needs-you/card";
import { HandoffNoteText } from "@/components/run/run-history";
import { NextRunInstructions } from "@/components/tasks/next-run-instructions";
import { usePlan } from "@/components/tasks/use-plan";
import { tooLong } from "@/lib/next-run-instructions";
import { sentence } from "@/lib/format";
import { Button } from "@/components/ui/button";

// A held task's card (it carries `fact:needs-human`): a task only a human can do is Done once they did it; a task its
// runs held opens its last run and is rescheduled from there. Both release the hold (`POST .../release`), with the
// optional instructions for the task's next run written above their buttons (one card wherever it shows). Plan, the
// card's last action, is for a person who would rather discuss the task than do what it asks: its start releases the
// hold too, and the planning session decides what becomes of the task.

export function HeldCard({
  project,
  taskKey,
  runId,
  reason,
  showRun = true,
  handoffRef,
}: {
  project: string;
  taskKey: string;
  /** The run that held it; none when a human or the planner did. */
  runId: string | null | undefined;
  reason: string | undefined;
  /** Open the last run, unless this is its page. */
  showRun?: boolean;
  /** The note its run's stop left for the next run, shown on the card. */
  handoffRef?: string | null | undefined;
}) {
  const release = useReleaseTask(project);
  const { plan, start } = usePlan(project);
  const [instructions, setInstructions] = useState("");
  const onRelease = () => {
    release.mutate({ key: taskKey, instructions: instructions.trim() });
  };
  const field = <NextRunInstructions value={instructions} onChange={setInstructions} />;
  const blocked = tooLong(instructions);
  const error = (release.error ?? plan.error)?.message;
  const planButton = (
    <Button
      writes
      size="sm"
      variant="secondary"
      pending={plan.isPending}
      onClick={() => {
        start(taskKey);
      }}
    >
      <Icon name="ai" />
      Plan
    </Button>
  );
  if (!runId) {
    return (
      <NeedsYouCard reason="Do what the task says, then choose Done." body={field} error={error}>
        <Button writes size="sm" disabled={blocked} pending={release.isPending} onClick={onRelease}>
          <Icon name="passed" />
          Done
        </Button>
        {planButton}
      </NeedsYouCard>
    );
  }
  return (
    <NeedsYouCard
      reason={`${sentence(reason ?? "its last run ended and the task is held")}.`}
      body={
        <>
          {handoffRef && <HandoffNoteText noteRef={handoffRef} />}
          {field}
        </>
      }
      error={error}
    >
      {showRun && (
        <Button size="sm" asChild>
          <Link to="/projects/$project/runs/$runId" params={{ project, runId }}>
            <Icon name="runs" />
            Open the last run
          </Link>
        </Button>
      )}
      <Button
        writes
        size="sm"
        variant={showRun ? "secondary" : "default"}
        disabled={blocked}
        pending={release.isPending}
        onClick={onRelease}
      >
        <Icon name="retry" />
        Reschedule
      </Button>
      {planButton}
    </NeedsYouCard>
  );
}
