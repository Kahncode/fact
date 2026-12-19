import type { Schemas } from "@/api/client";
import { DataTable } from "@/components/data-table";
import { Icon } from "@/components/icons";
import { RelativeTime } from "@/components/relative-time";
import { Empty } from "@/components/states";
import { apiDate, elapsedSeconds, formatDuration, formatUsd } from "@/lib/format";
import { stepExecutorIcon } from "@/lib/icons";
import { stepState, stepStatus } from "@/lib/run-status";
import type { Column } from "@/lib/table";
import { Tooltip } from "@/components/ui/tooltip";
import { StatusDot } from "@/components/ui/status-dot";

type Run = Schemas["RunDetail"];
type Step = Schemas["StepOut"];

// The run's step attempts in the order they ran (docs/spec/ui-runs.md, Run detail: Run detail):
// a row opens the attempt's side panel, as a click on its node in the graph does (`?step=<id>`).

/** What runs each step, for its icon's tooltip. */
const EXECUTOR_NAMES: Record<string, string> = {
  agent: "Agent",
  checks: "Checks",
  script: "Script",
  gate: "Gate",
  github: "GitHub",
};

function started(step: Step): number | null {
  const at = step.started_at ?? step.queued_at;
  return at ? apiDate(at).getTime() : null;
}

function columns(
  labels: ReadonlyMap<string, string>,
  order: ReadonlyMap<string, number>,
  now: Date,
  onSelect: (step: Step) => void,
): Column<Step>[] {
  const label = (step: Step) => labels.get(step.stage_id) ?? step.name ?? step.stage_id;
  return [
    {
      id: "order",
      header: "#",
      cell: (step) => <span className="font-mono text-muted-foreground">{order.get(step.id)}</span>,
      sort: (step) => order.get(step.id),
      align: "right",
      className: "w-10",
    },
    {
      id: "step",
      header: "Step",
      cell: (step) => (
        <button
          type="button"
          data-row-link
          onClick={() => {
            onSelect(step);
          }}
          className="inline-flex items-center gap-1.5 text-left font-medium hover:underline focus-visible:outline-none"
        >
          <Tooltip content={`${EXECUTOR_NAMES[step.executor] ?? step.executor} step`}>
            <span className="inline-flex">
              <Icon name={stepExecutorIcon(step.executor)} className="text-ink-muted" />
            </span>
          </Tooltip>
          {label(step)}
        </button>
      ),
      sort: label,
    },
    {
      id: "attempt",
      header: "Attempt",
      cell: (step) => step.attempt,
      sort: (step) => step.attempt,
      align: "right",
    },
    {
      id: "outcome",
      header: "Outcome",
      cell: (step) => (
        <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
          <StatusDot status={stepStatus(step)} />
          {stepState(step)}
        </span>
      ),
      sort: stepState,
    },
    {
      id: "started",
      header: "Started",
      cell: (step) => {
        const at = step.started_at ?? step.queued_at;
        return at ? <RelativeTime value={at} /> : "—";
      },
      sort: started,
      className: "whitespace-nowrap",
    },
    {
      id: "duration",
      header: "Duration",
      cell: (step) => {
        const seconds = elapsedSeconds(step.started_at, step.ended_at, now);
        return seconds === null ? "—" : formatDuration(seconds);
      },
      sort: (step) => elapsedSeconds(step.started_at, step.ended_at, now),
      align: "right",
      className: "font-mono whitespace-nowrap",
    },
    {
      id: "wait",
      header: "Wait",
      cell: (step) => (step.wait_seconds > 0 ? formatDuration(step.wait_seconds) : "—"),
      sort: (step) => step.wait_seconds,
      align: "right",
      className: "font-mono whitespace-nowrap",
    },
    {
      id: "cost",
      header: "Cost",
      cell: (step) => (step.cost_usd === null ? "—" : formatUsd(step.cost_usd)),
      sort: (step) => (step.cost_usd === null ? null : Number(step.cost_usd)),
      align: "right",
      className: "font-mono whitespace-nowrap",
    },
  ];
}

export function StepsTable({
  run,
  now,
  selected,
  onSelect,
}: {
  run: Pick<Run, "steps" | "manifest">;
  now: Date;
  selected: string | undefined;
  onSelect: (step: Step) => void;
}) {
  if (run.steps.length === 0) {
    return <Empty title="No steps yet" sketch="boat" size="small" />;
  }
  const labels = new Map((run.manifest ?? []).map((stage) => [stage.id, stage.label]));
  const ordered = [...run.steps].sort(
    (a, b) => (started(a) ?? Infinity) - (started(b) ?? Infinity),
  );
  // the execution order, 1..n by start time: the table's first column and its default sort
  const order = new Map(ordered.map((step, at) => [step.id, at + 1]));
  return (
    <DataTable
      label="Steps"
      columns={columns(labels, order, now, onSelect)}
      defaultSort={{ id: "order", direction: "asc" }}
      rows={ordered}
      rowKey={(step) => step.id}
      rowProps={(step) => ({
        "data-step": step.id,
        className: step.id === selected ? "bg-sage-soft" : undefined,
      })}
      linked
      rowKeys="Run"
      minWidth="min-w-[44rem]"
    />
  );
}
