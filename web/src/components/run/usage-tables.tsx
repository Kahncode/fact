import { type ReactNode, useState } from "react";

import type { Schemas } from "@/api/client";
import { CompactNumber } from "@/components/compact-number";
import { DataTable } from "@/components/data-table";
import { Section } from "@/components/ui/heading";
import { Segmented } from "@/components/ui/segmented";
import { formatDuration, formatUsd } from "@/lib/format";
import type { Column } from "@/lib/table";
import {
  byRoute,
  costUnknown,
  freshIn,
  fromStep,
  hasUsage,
  NONE,
  total,
  USAGE_HINTS,
  type Usage,
} from "@/lib/usage";

type Run = Schemas["RunDetail"];
type Step = Schemas["StepOut"];

// The run's usage (docs/spec/11-ui-and-notifications.md, Run detail): everything the PR's cost comment shows, from the
// same computation (`@/lib/usage`, mirroring `fact.core.step_usage`). One row per step attempt with usage and a total
// row, or (a toggle, shown when the run used more than one) the same totals per harness and model, each naming what ran
// under it where that differs from what was asked (the models served, the harness versions). A cost the harness did not report is unknown, never $0; the total
// adds the known costs and says how many are unknown. Each column's meaning is in its header's tooltip.

/** A count in its compact form (the exact value on hover), or `—` for none, as the comment shows them. */
function amount(value: number | null): ReactNode {
  return value ? <CompactNumber value={value} /> : NONE;
}

interface StepRow {
  id: string;
  usage: Usage;
  step?: Step;
  label: string;
}

interface RouteRow {
  id: string;
  usage: Usage;
  /** What ran under the route where it differs from what was asked: the served models and harness versions. */
  ran: string | null;
}

function distinct(values: readonly (string | null | undefined)[]): string[] {
  return [...new Set(values.filter((value): value is string => Boolean(value)))];
}

/** The models served other than the one asked for, and the harness versions that ran, of a route's steps. */
function ranUnder(steps: readonly Step[]): string | null {
  const served = distinct(
    steps.filter((step) => step.served_model !== step.model).map((step) => step.served_model),
  );
  const versions = distinct(steps.map((step) => step.harness_version));
  const parts = [
    served.length > 0 ? `served ${served.join(", ")}` : null,
    versions.length > 0 ? `${steps[0]?.harness ?? "harness"} ${versions.join(", ")}` : null,
  ];
  const text = parts.filter(Boolean).join(" · ");
  return text || null;
}

function cost(usage: Usage, isTotal: boolean): string {
  if (isTotal) {
    const known = formatUsd(usage.cost ?? 0);
    return usage.unknownCosts > 0 ? `${known} + ${String(usage.unknownCosts)} unknown` : known;
  }
  if (usage.cost === null) return costUnknown(usage) ? "unknown" : NONE;
  return formatUsd(usage.cost);
}

const NUMBER = { align: "right", className: "font-mono whitespace-nowrap" } as const;

/** The usage columns both tables share, from Duration to Cost. */
function usageColumns<T extends { id: string; usage: Usage }>(
  isTotal: (row: T) => boolean,
): Column<T>[] {
  const of = (pick: (usage: Usage) => number | null) => (row: T) => pick(row.usage);
  const countColumn = (
    id: string,
    header: string,
    hint: string,
    pick: (usage: Usage) => number | null,
  ): Column<T> => ({
    id,
    header,
    hint,
    cell: (row) => amount(pick(row.usage)),
    sort: of(pick),
    ...NUMBER,
  });
  return [
    {
      id: "duration",
      header: "Duration",
      hint: USAGE_HINTS.duration,
      cell: (row) =>
        row.usage.durationS === null ? "running" : formatDuration(row.usage.durationS),
      sort: of((usage) => usage.durationS),
      ...NUMBER,
    },
    countColumn("turns", "Turns", USAGE_HINTS.turns, (usage) => usage.turns),
    countColumn("peak", "Peak context", USAGE_HINTS.peakContext, (usage) => usage.peakContext),
    countColumn("uncached", "Uncached input", USAGE_HINTS.uncachedInput, freshIn),
    countColumn("cache_read", "Cache read", USAGE_HINTS.cacheRead, (usage) => usage.cacheRead),
    countColumn("cache_write", "Cache write", USAGE_HINTS.cacheWrite, (usage) => usage.cacheWrite),
    countColumn("output", "Output", USAGE_HINTS.output, (usage) => usage.tokensOut),
    {
      id: "cost",
      header: "Cost",
      hint: USAGE_HINTS.cost,
      cell: (row) => cost(row.usage, isTotal(row)),
      sort: of((usage) => usage.cost),
      ...NUMBER,
    },
  ];
}

function stepColumns(onSelect: (step: Step) => void): Column<StepRow>[] {
  const isTotal = (row: StepRow) => row.step === undefined;
  return [
    {
      id: "stage",
      header: "Stage",
      cell: (row) => {
        const { step } = row;
        const text = row.usage.partial && step ? `${row.label} (cut short)` : row.label;
        if (!step) return text;
        return (
          <button
            type="button"
            data-row-link
            onClick={() => {
              onSelect(step);
            }}
            className="text-left font-medium hover:underline focus-visible:outline-none"
          >
            {text}
          </button>
        );
      },
      sort: (row) => row.label,
    },
    {
      id: "attempt",
      header: "Attempt",
      cell: (row) =>
        isTotal(row) ? `${String(row.usage.attempt)} steps` : String(row.usage.attempt),
      sort: (row) => row.usage.attempt,
      ...NUMBER,
    },
    {
      id: "route",
      header: "Harness / model",
      cell: (row) => row.usage.route,
      sort: (row) => row.usage.route,
      className: "whitespace-nowrap",
    },
    ...usageColumns<StepRow>(isTotal),
  ];
}

const ROUTE_COLUMNS: Column<RouteRow>[] = [
  {
    id: "route",
    header: "Harness / model",
    cell: (row) => (
      <>
        {row.id}
        {row.ran && <div className="text-xs text-muted-foreground">{row.ran}</div>}
      </>
    ),
    sort: (row) => row.id,
    className: "whitespace-nowrap",
  },
  {
    id: "steps",
    header: "Steps",
    cell: (row) => row.usage.attempt,
    sort: (row) => row.usage.attempt,
    ...NUMBER,
  },
  ...usageColumns<RouteRow>(() => true),
];

/** The run's steps with usage, in the order the API lists them, as the comment lists them. */
function stepRows(run: Pick<Run, "steps" | "manifest">): StepRow[] {
  const labels = new Map((run.manifest ?? []).map((stage) => [stage.id, stage.label]));
  return run.steps
    .map((step) => ({ step, usage: fromStep(step) }))
    .filter(({ usage }) => hasUsage(usage))
    .map(({ step, usage }) => {
      const stage = labels.get(step.stage_id) ?? step.stage_id;
      const label = step.name && step.name !== step.stage_id ? `${stage} · ${step.name}` : stage;
      return { id: step.id, step, usage, label };
    });
}

type View = "step" | "route";

const VIEWS = [
  { id: "step", label: "Per step" },
  { id: "route", label: "Per harness and model" },
] as const;

/** The run's Usage section: its heading, then the table per step, or per harness and model when chosen. */
export function UsageSection({
  run,
  onSelect,
}: {
  run: Pick<Run, "steps" | "manifest">;
  onSelect: (step: Step) => void;
}) {
  const [view, setView] = useState<View>("step");
  const rows = stepRows(run);
  const routes = [...byRoute(rows.map((row) => row.usage)).entries()].map(([name, group]) => ({
    id: name,
    usage: total(group),
    ran: ranUnder(rows.flatMap((row) => (row.step && row.usage.route === name ? [row.step] : []))),
  }));
  // with one harness and model its table is the total row again
  const shown = routes.length > 1 ? view : "step";
  return (
    <Section
      id="run-usage"
      title="Usage"
      actions={
        routes.length > 1 && (
          <Segmented label="Usage view" segments={VIEWS} value={view} onChange={setView} />
        )
      }
    >
      {rows.length === 0 ? (
        <p className="text-sm text-muted-foreground">No step has reported usage yet.</p>
      ) : shown === "step" ? (
        <DataTable
          label="Usage per step"
          columns={stepColumns(onSelect)}
          rows={rows}
          rowKey={(row) => row.id}
          footer={{ id: "total", label: "Total", usage: total(rows.map((row) => row.usage)) }}
          linked
          minWidth="min-w-[72rem]"
        />
      ) : (
        <DataTable
          label="Usage per harness and model"
          columns={ROUTE_COLUMNS}
          rows={routes}
          rowKey={(row) => row.id}
          minWidth="min-w-[60rem]"
        />
      )}
    </Section>
  );
}
