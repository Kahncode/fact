import type { KeyboardEvent } from "react";

import type { Schemas } from "@/api/client";
import { DataTable } from "@/components/data-table";
import { AttemptsCell, CountShare, PerRunCell, StageName } from "@/components/insights/stage-cells";
import type { SparkDay } from "@/components/insights/stage-sparkline";
import type { StageLink } from "@/components/run/run-graph";
import { Empty } from "@/components/states";
import { formatDuration, formatUsd } from "@/lib/format";
import { formatCost } from "@/lib/insights";
import type { Column } from "@/lib/table";
import { cn } from "@/lib/utils";
import { formatChange } from "@/lib/workflow-versions";

// A workflow's stage table (docs/spec/ui-insights.md, Stages): six columns, the stage,
// the runs that reached it, attempts per run (with its bar of runs by attempts, the only bar of the table), time per run
// and cost per run (each its average per run, a sparkline of its daily median and the change of its average against the
// previous window or version), and the runs that failed there. Stage time is the machine time of the stage's steps in
// a run, every attempt added; averages are over the runs that reached the stage. Totals and tokens are in the stage
// panel. Linked to the workflow's graph (`link`): a row the pointer or focus is on lights its node, and a click (or
// Enter, Space) picks it.

type StageInsight = Schemas["StageInsight"];

const NUMBER = { align: "right", className: "font-mono whitespace-nowrap" } as const;

/** What the columns need beyond a stage: the runs counted, each stage's "new in", why a change may be missing. */
export interface StageContext {
  runs: number;
  newIn: (stage: StageInsight) => number | null;
  /** Why a stage's change is `—`: nothing to compare against in the previous window or version. */
  missing: string;
}

function timeDays(stage: StageInsight): SparkDay[] {
  return stage.days.map((day) => ({
    day: day.day,
    median: day.seconds?.median ?? null,
    runs: day.runs,
  }));
}

function costDays(stage: StageInsight): SparkDay[] {
  return stage.days.map((day) => ({
    day: day.day,
    median: day.cost_usd?.median ?? null,
    runs: day.runs,
    unknown: day.cost_unknown_runs,
  }));
}

function numberOrNull(value: string | null | undefined): number | null {
  return value === null || value === undefined ? null : Number(value);
}

function perRunColumns(context: StageContext): Column<StageInsight>[] {
  return [
    {
      id: "time",
      header: "Time per run",
      hint: "Its average per run (the machine time of the stage's steps, every attempt added), its daily median over the window, and the change of its average against the previous window or version",
      cell: (stage) => (
        <PerRunCell
          label="Time per run"
          average={formatDuration(stage.machine_seconds_per_run)}
          days={timeDays(stage)}
          format={formatDuration}
          change={formatChange(
            stage.machine_seconds_per_run,
            stage.previous_machine_seconds_per_run,
            "relative",
          )}
          previous={stage.previous_machine_seconds_per_run}
          missing={context.missing}
        />
      ),
      sort: (stage) => stage.machine_seconds_per_run,
      ...NUMBER,
    },
    {
      id: "cost",
      header: "Cost per run",
      hint: "Its average per run (marked + when some of its steps reported no cost), its daily median over the window, and the change of its average against the previous window or version",
      cell: (stage) => (
        <PerRunCell
          label="Cost per run"
          average={formatCost(stage.cost_per_run_usd, stage.cost_unknown_steps)}
          days={costDays(stage)}
          format={formatUsd}
          change={formatChange(
            Number(stage.cost_per_run_usd),
            numberOrNull(stage.previous_cost_per_run_usd),
            "relative",
          )}
          previous={numberOrNull(stage.previous_cost_per_run_usd)}
          missing={context.missing}
        />
      ),
      sort: (stage) => Number(stage.cost_per_run_usd),
      ...NUMBER,
    },
  ];
}

function columns(context: StageContext): Column<StageInsight>[] {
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
      hint: "Its bar: the runs that needed the stage once (lightest green), twice, three times, or four or more (darkest)",
      cell: (stage) => <AttemptsCell stage={stage} />,
      sort: (stage) => (stage.runs ? stage.attempts / stage.runs : null),
      ...NUMBER,
    },
    ...perRunColumns(context),
    {
      id: "failed",
      header: "Failed here",
      hint: "The runs that failed at the stage, and their share of the runs that reached it",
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
    return <Empty title="No stages in this range" sketch="boat" size="small" />;
  }
  return (
    <DataTable
      label={label}
      columns={columns(context)}
      rows={stages}
      rowKey={(stage) => stage.stage_id}
      rowProps={(stage: StageInsight) => linkedRow(link, stage)}
      minWidth="min-w-[64rem]"
    />
  );
}
