import type { Schemas } from "@/api/client";
import { Tooltip } from "@/components/ui/tooltip";
import { formatDuration, formatUsd } from "@/lib/format";

// A task's totals over every run of it (`TaskOut.totals`): its run count, machine time, time waiting for a person and cost. The cost
// is the known costs' sum, with the steps whose cost is unknown counted apart, never read as 0.

type Totals = Schemas["TaskTotals"];

function plural(count: number, one: string): string {
  return `${String(count)} ${one}${count === 1 ? "" : "s"}`;
}

/** "$1.75", and "+2 unknown" when some steps that ran a model reported no cost. */
export function TotalCost({ totals }: { totals: Totals }) {
  return (
    <span className="whitespace-nowrap">
      <span className="font-mono">{formatUsd(totals.cost_usd)}</span>
      {totals.cost_unknown_steps > 0 && (
        <span className="text-muted-foreground"> +{totals.cost_unknown_steps} unknown</span>
      )}
    </span>
  );
}

/**
 * A table cell: "2 runs  18m  $1.75+" (its run count, machine time and known cost, the + when some cost is unknown),
 * the rest in a tooltip.
 */
export function RunTotalsCell({ totals }: { totals: Totals | null | undefined }) {
  if (!totals?.runs) return <span className="text-muted-foreground">—</span>;
  const unknown = totals.cost_unknown_steps;
  const detail = [
    `${plural(totals.runs, "run")} · machine time ${formatDuration(totals.machine_seconds)}`,
    `waiting for you ${formatDuration(totals.human_wait_seconds)}`,
    unknown > 0 ? `${plural(unknown, "step")} with an unknown cost, not counted` : "",
  ]
    .filter(Boolean)
    .join(" · ");
  return (
    <Tooltip content={detail}>
      <span tabIndex={0} className="inline-flex gap-2 whitespace-nowrap">
        <span>{plural(totals.runs, "run")}</span>
        <span className="font-mono text-muted-foreground">
          {formatDuration(totals.machine_seconds)}
        </span>
        <span className="font-mono text-muted-foreground">
          {formatUsd(totals.cost_usd)}
          {unknown > 0 && "+?"}
        </span>
      </span>
    </Tooltip>
  );
}
