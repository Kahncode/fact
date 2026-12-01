import type { KeyboardEvent } from "react";

import type { Schemas } from "@/api/client";
import { DataTable } from "@/components/data-table";
import {
  AttemptsCell,
  CountShare,
  StageName,
  TimeCell,
  TrendCell,
} from "@/components/insights/stage-cells";
import type { StageLink } from "@/components/run/run-graph";
import { formatUsd } from "@/lib/format";
import type { Column } from "@/lib/table";
import { cn } from "@/lib/utils";

// A workflow's stage table (docs/spec/11-ui-and-notifications.md, Workflow dashboard, Stages): seven columns, the
// stage, the runs that reached it, attempts per run, average time per run, its time day by day, average cost per run
// and the runs that failed there. Stage time is the machine time of the stage's steps in a run, every attempt added;
// averages are over the runs that reached the stage. Totals and tokens are in the stage panel. Linked to the
// workflow's graph (`link`): a row the pointer or focus is on lights its node, and a click (or Enter, Space) picks it.

type StageInsight = Schemas["StageInsight"];

const NUMBER = { align: "right", className: "font-mono whitespace-nowrap" } as const;

/** What the columns need beyond a stage: the runs counted, the longest time per run, each stage's "new in". */
export interface StageContext {
  runs: number;
  newIn: (stage: StageInsight) => number | null;
}

function columns(context: StageContext, largest: number): Column<StageInsight>[] {
  return [
    {
      id: "stage",
      header: "Stage",
      cell: (stage) => <StageName stage={stage} newIn={context.newIn(stage)} />,
      sort: (stage) => stage.label,
    },
    {
      id: "runs",
      header: "Runs",
      hint: "The runs that reached the stage, and their share of the runs",
      cell: (stage) => <CountShare count={stage.runs} of={context.runs} />,
      sort: (stage) => stage.runs,
      ...NUMBER,
    },
    {
      id: "attempts",
      header: "Attempts per run",
      hint: "Its bar: how many runs needed the stage once, twice, three times, four or more",
      cell: (stage) => <AttemptsCell stage={stage} />,
      sort: (stage) => (stage.runs ? stage.attempts / stage.runs : null),
      ...NUMBER,
    },
    {
      id: "time",
      header: "Average time per run",
      hint: "Machine time of the stage's steps in a run, every attempt added",
      cell: (stage) => <TimeCell seconds={stage.machine_seconds_per_run} largest={largest} />,
      sort: (stage) => stage.machine_seconds_per_run,
      ...NUMBER,
    },
    {
      id: "trend",
      header: "Time day by day",
      hint: "Its daily median over the window, and the change of its average against the previous window or version",
      cell: (stage) => <TrendCell stage={stage} />,
      sort: (stage) =>
        stage.previous_machine_seconds_per_run
          ? stage.machine_seconds_per_run / stage.previous_machine_seconds_per_run
          : null,
      ...NUMBER,
    },
    {
      id: "cost",
      header: "Average cost per run",
      hint: "Marked + when some of its steps reported no cost",
      cell: (stage) =>
        `${formatUsd(stage.cost_per_run_usd)}${stage.cost_unknown_steps > 0 ? "+" : ""}`,
      sort: (stage) => Number(stage.cost_per_run_usd),
      ...NUMBER,
    },
    {
      id: "failed",
      header: "Failed here",
      cell: (stage) => <CountShare count={stage.failed_runs} of={stage.runs} />,
      sort: (stage) => stage.failed_runs,
      ...NUMBER,
    },
  ];
}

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
  label = "Stages",
  stages,
  context,
  link,
}: {
  label?: string;
  stages: readonly StageInsight[];
  context: StageContext;
  link: StageLink;
}) {
  if (stages.length === 0) {
    return <p className="text-sm text-muted-foreground">No stage ran in this range.</p>;
  }
  const largest = Math.max(0, ...stages.map((stage) => stage.machine_seconds_per_run));
  return (
    <DataTable
      label={label}
      columns={columns(context, largest)}
      rows={stages}
      rowKey={(stage) => stage.stage_id}
      rowProps={(stage: StageInsight) => linkedRow(link, stage)}
      minWidth="min-w-[64rem]"
    />
  );
}
