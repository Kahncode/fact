import type { useStopComparison } from "@/api/comparison-queries";
import { OutsideSheet } from "@/components/header-actions";
import { Icon } from "@/components/icons";
import { ActionError } from "@/components/improve/improve-actions";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import type { ComparisonRow } from "@/lib/comparisons";

// Stop comparison (docs/spec/benchmarks.md, Stopping): it ends every run of the comparison, so it asks first, and it is
// never called just "Stop", which on a run's page stops that run alone.

export function StopButton({
  size = "default",
  onAsk,
}: {
  size?: "default" | "sm";
  onAsk: () => void;
}) {
  return (
    <Button
      writes
      variant={size === "sm" ? "secondary" : "destructive"}
      size={size}
      onClick={onAsk}
    >
      <Icon name="stop" />
      Stop comparison
    </Button>
  );
}

function runs(count: number): string {
  return count === 1 ? "run" : "runs";
}

/** What stopping does: `running` how many of its runs go now, when known. */
function stops(comparison: ComparisonRow, running: number | undefined): string {
  const left = comparison.runs - comparison.runs_ended;
  if (comparison.state === "waiting")
    return `Its ${String(left)} ${runs(left)} left never ${left === 1 ? "starts" : "start"}.`;
  if (running === undefined) return "Its runs in progress are stopped, and the others never start.";
  const others = left - running;
  const going =
    running === 1
      ? "Its run in progress is stopped"
      : `Its ${String(running)} runs in progress are stopped`;
  if (others <= 0) return `${going}.`;
  return `${going}, and the ${others === 1 ? "other never starts" : `${String(others)} others never start`}.`;
}

/** Asks, then stops the comparison; `onClose` once it is stopped or the person changed their mind. */
export function StopDialog({
  comparison,
  running,
  stop,
  onClose,
}: {
  comparison: ComparisonRow;
  running?: number | undefined;
  stop: ReturnType<typeof useStopComparison>;
  onClose: () => void;
}) {
  const ended = comparison.runs_ended;
  const stay =
    ended === 0
      ? ""
      : `The ${String(ended)} that ended ${ended === 1 ? "stays, with its result" : "stay, with their results"}. `;
  return (
    <ConfirmDialog
      question="Stop this comparison?"
      deletes={`${stops(comparison, running)} ${stay}`.trim()}
      stays="Comparing again later runs only what is missing."
      action="Stop comparison"
      icon="stop"
      pending={stop.isPending}
      onCancel={onClose}
      onConfirm={() => {
        stop.mutate(comparison.id, { onSettled: onClose });
      }}
    />
  );
}

/** What a refused stop said. */
export function StopError({ stop }: { stop: ReturnType<typeof useStopComparison> }) {
  return (
    <OutsideSheet>
      <ActionError error={stop.error} what="stop the comparison" />
    </OutsideSheet>
  );
}
