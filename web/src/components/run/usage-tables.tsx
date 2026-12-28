import { type ReactNode, useState } from "react";

import type { Schemas } from "@/api/client";
import { CompactNumber } from "@/components/compact-number";
import { DataTable } from "@/components/data-table";
import { UsageList } from "@/components/run/usage-list";
import {
  routeRows,
  stepRows,
  usageCost,
  type RouteRow,
  type StepRow,
} from "@/components/run/usage-rows";
import { Empty } from "@/components/states";
import { FoldedCard } from "@/components/ui/folded-card";
import { Section } from "@/components/ui/heading";
import { Segmented } from "@/components/ui/segmented";
import { formatDuration } from "@/lib/format";
import { useNarrow } from "@/lib/narrow";
import type { Column } from "@/lib/table";
import { freshIn, NONE, total, USAGE_HINTS, type Usage } from "@/lib/usage";

type Run = Schemas["RunDetail"];
type Step = Schemas["StepOut"];

// The run's usage (docs/spec/ui-runs.md, Run detail), from the same computation as Insights
// (`@/lib/usage`, mirroring `fact.core.step_usage`). One row per step attempt with usage and a total row, or (a toggle, shown when the run used more than one) the same totals per harness and model, each naming the
// harness versions that ran. The model is the main one that answered, after its provider when the code names one; under it, how many others answered and the one asked for where they differ. An unknown cost is never $0; the total
// adds the known costs and says how many are unknown. Each column's meaning is in its header's tooltip.

/** A count in its compact form (the exact value on hover), or `—` for none. */
function amount(value: number | null): ReactNode {
  return value ? <CompactNumber value={value} /> : NONE;
}

const NUMBER = { align: "right", className: "font-mono whitespace-nowrap" } as const;

/** A row's harness and model, and under it, muted, what the row says of them. */
function routeCell(route: string, note?: string | null): ReactNode {
  return (
    <>
      {route}
      {note && <div className="text-xs text-muted-foreground">{note}</div>}
    </>
  );
}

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
      cell: (row) => usageCost(row.usage, isTotal(row)),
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
      cell: (row) => routeCell(row.usage.route, row.note),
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
    cell: (row) => routeCell(row.id, row.ran),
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

type View = "step" | "route";

const VIEWS = [
  { id: "step", label: "Per step" },
  { id: "route", label: "Per harness and model" },
] as const;

/**
 * The run's Usage section: its heading, then the table per step, or per harness and model when chosen. On a narrow
 * window, a folded card with how many sessions and their cost, its rows a list (`UsageList`).
 */
export function UsageSection({
  run,
  onSelect,
}: {
  run: Pick<Run, "steps" | "manifest">;
  onSelect: (step: Step) => void;
}) {
  const narrow = useNarrow();
  const [view, setView] = useState<View>("step");
  const rows = stepRows(run);
  const routes = routeRows(rows);
  // with one harness and model its table is the total row again
  const shown = routes.length > 1 ? view : "step";
  const all = { id: "total", label: "Total", usage: total(rows.map((row) => row.usage)) };
  const views = routes.length > 1 && (
    <Segmented label="Usage view" segments={VIEWS} value={view} onChange={setView} />
  );
  if (narrow) {
    const figure = `${String(rows.length)} ${rows.length === 1 ? "session" : "sessions"}, ${usageCost(all.usage, true)}`;
    return (
      <FoldedCard title="Usage" value={rows.length === 0 ? "none yet" : figure}>
        {rows.length === 0 ? (
          <Empty title="No usage yet" sketch="clock" size="small" />
        ) : (
          <div className="flex flex-col gap-3">
            {views}
            <UsageList rows={shown === "step" ? rows : routes} all={all} />
          </div>
        )}
      </FoldedCard>
    );
  }
  return (
    <Section id="run-usage" title="Usage" actions={views}>
      {rows.length === 0 ? (
        <Empty title="No usage yet" sketch="clock" size="small" />
      ) : shown === "step" ? (
        <DataTable
          label="Usage per step"
          columns={stepColumns(onSelect)}
          rows={rows}
          rowKey={(row) => row.id}
          footer={all}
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
