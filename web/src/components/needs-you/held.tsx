import { Link } from "@tanstack/react-router";

import { useReleaseTask } from "@/api/task-queries";
import { Icon } from "@/components/icons";
import { NeedsYouCard } from "@/components/needs-you/card";
import { HandoffNoteText } from "@/components/run/run-history";
import { sentence } from "@/lib/format";
import { Button } from "@/components/ui/button";

// A held task's card (it carries `fact:needs-human`): a task only a human can do is Done once they did it; a task its
// runs held opens its last run and is rescheduled from there. Both release the hold (`POST .../release`).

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
  const onRelease = () => {
    release.mutate(taskKey);
  };
  if (!runId) {
    return (
      <NeedsYouCard
        reason="Do what the task says, then choose Done."
        error={release.error?.message}
      >
        <Button writes size="sm" pending={release.isPending} onClick={onRelease}>
          <Icon name="passed" />
          Done
        </Button>
      </NeedsYouCard>
    );
  }
  return (
    <NeedsYouCard
      reason={`${sentence(reason ?? "its last run ended and the task is held")}.`}
      body={handoffRef ? <HandoffNoteText noteRef={handoffRef} /> : undefined}
      error={release.error?.message}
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
        pending={release.isPending}
        onClick={onRelease}
      >
        <Icon name="retry" />
        Reschedule
      </Button>
    </NeedsYouCard>
  );
}
