import type { ReactNode } from "react";

import { StatusChip, Tag } from "@/components/ui/chip";
import {
  comparisonName,
  isGoing,
  NEXT_STEPS,
  setupNames,
  type ComparisonRow,
} from "@/lib/comparisons";
import type { Status } from "@/lib/status";

// What the Comparisons list, a comparison's page and an experiment's Comparisons section share (docs/spec/benchmarks.md,
// The Comparisons view): where a comparison stands, its setups, and its result in one line.

const STATES: Record<ComparisonRow["state"], { status: Status; label: string }> = {
  waiting: { status: "queued", label: "Waiting" },
  running: { status: "running", label: "Running" },
  finished: { status: "passed", label: "Finished" },
  stopped: { status: "failed", label: "Stopped" },
  ended_early: { status: "failed", label: "Ended early" },
};

export function ComparisonChip({
  state,
  size = "default",
}: {
  state: ComparisonRow["state"];
  size?: "default" | "sm";
}) {
  const shown = STATES[state];
  return (
    <StatusChip status={shown.status} size={size}>
      {shown.label}
    </StatusChip>
  );
}

/** What a comparison is called: its experiment in mono, as every name of the project's code. */
export function ComparisonName({ experiment }: Pick<ComparisonRow, "experiment">) {
  const name = comparisonName(experiment);
  return experiment === null ? name : <span className="font-mono">{name}</span>;
}

/** What it compares, the reference first. */
export function SetupTags({ comparison }: { comparison: ComparisonRow }) {
  return (
    <span className="flex flex-wrap gap-1">
      {setupNames(comparison).map((name) => (
        <Tag key={name} muted>
          {name}
        </Tag>
      ))}
    </span>
  );
}

/** `7 of 27`: how many of its runs ended. */
export function RunsDone({
  comparison,
}: {
  comparison: Pick<ComparisonRow, "runs" | "runs_ended">;
}) {
  return (
    <span className="font-mono whitespace-nowrap">
      {comparison.runs_ended} of {comparison.runs}
    </span>
  );
}

/** Its report's next step, if it has one, and the line under it; what stands there without a report. */
export function ResultLine({ comparison }: { comparison: ComparisonRow }): ReactNode {
  const { verdict } = comparison;
  if (!verdict)
    return (
      <span className="text-muted-foreground">{isGoing(comparison) ? "—" : "Not analysed"}</span>
    );
  return (
    <span className="flex min-w-40 flex-col gap-0.5">
      {verdict.next_step && <span className="font-medium">{NEXT_STEPS[verdict.next_step]}</span>}
      <span className="text-xs text-muted-foreground">{verdict.summary}</span>
    </span>
  );
}
