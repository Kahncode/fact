import type { KeyboardEvent } from "react";

import type { Schemas } from "@/api/client";
import { DataTable } from "@/components/data-table";
import { formatDuration, formatUsd } from "@/lib/format";
import { tokenColumns } from "@/components/insights/token-columns";
import type { StageLink } from "@/components/run/run-graph";
import { failureRate, formatCost, formatShare } from "@/lib/insights";
import type { Column } from "@/lib/table";
import { cn } from "@/lib/utils";

type StageInsight = Schemas["StageInsight"];

// A workflow's per-stage numbers (docs/spec/11-ui-and-notifications.md, Insights): cost and machine time per stage,
// attempts and retries, tokens, and where runs fail. Cost and time count finished steps only; a cost some steps did not
// report ends in `+`. "Total" is a sum, "Avg" a sum over the runs that reached the stage. Linked to the workflow's
// graph (`link`): a row the pointer or focus is on lights its node, and a click (or Enter, Space) picks its stage.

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
  ...tokenColumns<StageInsight>((stage) => stage.tokens),
  {
    id: "failed",
    header: "Failed runs",
    cell: (stage) => `${String(stage.failed_runs)} (${formatShare(failureRate(stage))})`,
    sort: (stage) => stage.failed_runs,
    ...NUMBER,
  },
];

/** A row's attributes when the table is linked to the graph: focusable, hover and focus report, a click picks. */
function linkedRow(link: StageLink, stage: StageInsight) {
  const id = stage.stage_id;
  const picked = link.picked === id;
  return {
    "data-stage": id,
    tabIndex: 0,
    "aria-selected": picked,
    className: cn(
      "cursor-pointer focus-visible:outline-2 focus-visible:-outline-offset-2 focus-visible:outline-sage",
      picked
        ? "bg-sage-soft hover:bg-sage-soft"
        : link.highlighted === id && "bg-sage-soft/50 hover:bg-sage-soft/50",
    ),
    onMouseEnter: () => {
      link.onHover(id);
    },
    onMouseLeave: () => {
      link.onHover(null);
    },
    onFocus: () => {
      link.onHover(id);
    },
    onBlur: () => {
      link.onHover(null);
    },
    onClick: () => {
      link.onPick(id);
    },
    onKeyDown: (event: KeyboardEvent) => {
      if (event.key !== "Enter" && event.key !== " ") return;
      event.preventDefault();
      link.onPick(id);
    },
  };
}

export function StagesTable({
  stages,
  link,
}: {
  stages: readonly StageInsight[];
  link?: StageLink | undefined;
}) {
  if (stages.length === 0) {
    return <p className="text-sm text-muted-foreground">No stage ran in this range.</p>;
  }
  return (
    <DataTable
      label="Stages"
      columns={COLUMNS}
      rows={stages}
      rowKey={(stage) => stage.stage_id}
      {...(link && { rowProps: (stage: StageInsight) => linkedRow(link, stage) })}
      minWidth="min-w-[76rem]"
    />
  );
}
