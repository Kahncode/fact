import type { Schemas } from "@/api/client";
import { DataTable } from "@/components/data-table";
import { formatDuration, formatUsd } from "@/lib/format";
import { failingStages, failureRate, formatCost, formatShare } from "@/lib/insights";
import type { Column } from "@/lib/table";

type StageInsight = Schemas["StageInsight"];

// A workflow's per-stage numbers (docs/spec/11-ui-and-notifications.md, Insights): cost and machine time per stage,
// attempts and retries, and where runs fail. Cost and time count finished steps only; a cost some steps did not
// report ends in `+`. "Total" is a sum, "Avg" a sum over the runs that reached the stage.

const NUMBER = { align: "right", className: "font-mono whitespace-nowrap" } as const;

const COLUMNS: Column<StageInsight>[] = [
  {
    id: "stage",
    header: "Stage",
    cell: (stage) => <span className="font-medium">{stage.label}</span>,
    sort: (stage) => stage.label,
  },
  {
    id: "runs",
    header: "Runs",
    cell: (stage) => stage.runs,
    sort: (stage) => stage.runs,
    ...NUMBER,
  },
  {
    id: "attempts",
    header: "Attempts",
    cell: (stage) => stage.attempts,
    sort: (stage) => stage.attempts,
    ...NUMBER,
  },
  {
    id: "retries",
    header: "Retries",
    cell: (stage) => stage.retries,
    sort: (stage) => stage.retries,
    ...NUMBER,
  },
  {
    id: "cost",
    header: "Total cost",
    cell: (stage) => formatCost(stage.cost_usd, stage.cost_unknown_steps),
    sort: (stage) => Number(stage.cost_usd),
    ...NUMBER,
  },
  {
    id: "cost_per_run",
    header: "Avg cost per run",
    cell: (stage) => formatUsd(stage.cost_per_run_usd),
    sort: (stage) => Number(stage.cost_per_run_usd),
    ...NUMBER,
  },
  {
    id: "time",
    header: "Total machine time",
    cell: (stage) => formatDuration(stage.machine_seconds),
    sort: (stage) => stage.machine_seconds,
    ...NUMBER,
  },
  {
    id: "time_per_run",
    header: "Avg machine time per run",
    cell: (stage) => formatDuration(stage.machine_seconds_per_run),
    sort: (stage) => stage.machine_seconds_per_run,
    ...NUMBER,
  },
  {
    id: "failed",
    header: "Failed runs",
    cell: (stage) => `${String(stage.failed_runs)} (${formatShare(failureRate(stage))})`,
    sort: (stage) => stage.failed_runs,
    ...NUMBER,
  },
];

export function StagesTable({ stages }: { stages: readonly StageInsight[] }) {
  if (stages.length === 0) {
    return <p className="text-sm text-muted-foreground">No stage ran in this range.</p>;
  }
  return (
    <DataTable
      label="Stages"
      columns={COLUMNS}
      rows={stages}
      rowKey={(stage) => stage.stage_id}
      minWidth="min-w-[52rem]"
    />
  );
}

/** Where runs fail: one bar per stage some run failed at, longest first, each labelled with its count. */
export function WhereRunsFail({ stages }: { stages: readonly StageInsight[] }) {
  const failing = failingStages(stages);
  const most = failing[0]?.failed_runs ?? 0;
  return (
    <section aria-labelledby="where-runs-fail" className="flex flex-col gap-2">
      <h2 id="where-runs-fail" className="text-lg font-semibold">
        Where runs fail
      </h2>
      {failing.length === 0 ? (
        <p className="text-sm text-muted-foreground">No run failed in this range.</p>
      ) : (
        <ul aria-label="Failed runs by stage" className="flex flex-col gap-1.5">
          {failing.map((stage) => (
            <li
              key={stage.stage_id}
              aria-label={`${stage.label}: ${String(stage.failed_runs)} failed`}
              className="grid grid-cols-[10rem_1fr] items-center gap-3 text-sm"
            >
              <span className="truncate">{stage.label}</span>
              <span className="flex items-center gap-2">
                <span
                  aria-hidden="true"
                  className="h-3 rounded-r-sm bg-chart-failed"
                  style={{ width: `${String((stage.failed_runs / most) * 80)}%` }}
                />
                <span className="font-mono font-bold">{stage.failed_runs}</span>
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
