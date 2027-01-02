import type { Schemas } from "@/api/client";
import { DataTable } from "@/components/data-table";
import { Icon } from "@/components/icons";
import { RelativeTime } from "@/components/relative-time";
import { Empty } from "@/components/states";
import { foldedInto, foldedWarnings, shownSteps } from "@/lib/folded-steps";
import { elapsedSeconds, formatDuration, formatUsd } from "@/lib/format";
import { STEP_EXECUTOR_ICONS } from "@/lib/icons";
import { stepState, stepStatus, type StepRun } from "@/lib/run-status";
import { inOrder, stageLabels, startedAt, stepLabel } from "@/lib/step-order";
import type { Column } from "@/lib/table";
import { Tooltip } from "@/components/ui/tooltip";
import { StatusDot } from "@/components/ui/status-dot";

type Run = Schemas["RunDetail"];
type Step = Schemas["StepOut"];

// The run's step attempts in the order they ran (docs/spec/ui-runs.md, Run detail: Run detail):
// a row opens the attempt's side panel, as a click on its node in the graph does (`?step=<id>`). A narrow window shows
// `StepsList` instead.

/** What runs each step, for its icon's tooltip. */
const EXECUTOR_NAMES: Record<Schemas["StepExecutor"], string> = {
  agent: "Agent",
  shell: "Script",
  github: "GitHub",
  gate: "Gate",
  notify: "Notification",
};

function columns(
  run: StepRun,
  labels: ReadonlyMap<string, string>,
  warnings: (step: Step) => readonly string[],
  order: ReadonlyMap<string, number>,
  now: Date,
  onSelect: (step: Step) => void,
): Column<Step>[] {
  const label = (step: Step) => stepLabel(step, labels);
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
          <Tooltip content={`${EXECUTOR_NAMES[step.executor]} step`}>
            <span className="inline-flex">
              <Icon name={STEP_EXECUTOR_ICONS[step.executor]} className="text-ink-muted" />
            </span>
          </Tooltip>
          {label(step)}
          {warnings(step).length > 0 && (
            <span className="inline-flex" title={warnings(step).join("\n")}>
              <Icon
                name="error"
                className="size-3.5 text-status-waiting"
                aria-label="A step after it warned"
              />
            </span>
          )}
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
          <StatusDot status={stepStatus(step, run)} />
          {stepState(step, run)}
        </span>
      ),
      sort: (step) => stepState(step, run),
    },
    {
      id: "started",
      header: "Started",
      cell: (step) => {
        const at = step.started_at ?? step.queued_at;
        return at ? <RelativeTime value={at} /> : "—";
      },
      sort: startedAt,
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
  run: Pick<Run, "steps" | "manifest" | "outcome" | "end" | "paused">;
  now: Date;
  selected: string | undefined;
  onSelect: (step: Step) => void;
}) {
  const steps = shownSteps(run);
  if (steps.length === 0) {
    return <Empty title="No steps yet" sketch="boat" size="small" />;
  }
  const labels = stageLabels(run);
  const ordered = inOrder(steps);
  // the execution order, 1..n by start time: the table's first column and its default sort
  const order = new Map(ordered.map((step, at) => [step.id, at + 1]));
  const owners = foldedInto(run);
  const warnings = (step: Step) => foldedWarnings(run, step, owners);
  return (
    <DataTable
      label="Steps"
      columns={columns(run, labels, warnings, order, now, onSelect)}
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
