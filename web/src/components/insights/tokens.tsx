import type { Schemas } from "@/api/client";
import { DataTable } from "@/components/data-table";
import { Empty } from "@/components/states";
import { Heading } from "@/components/ui/heading";
import { CompactNumber } from "@/components/compact-number";
import type { Column } from "@/lib/table";
import { USAGE_HINTS } from "@/lib/usage";
import { NUMBER, tokenColumns } from "@/components/insights/token-columns";

type TokenTotals = Schemas["TokenTotals"];
type ModelUsage = Schemas["ModelUsage"];

// Tokens over the window (docs/spec/ui-insights.md, Insights): one row per harness and served model (the
// one asked for when the harness reported none) with its steps, its tokens in the four parts billed at different rates,
// its known cost and how many steps reported none, and the window's total last. Finished steps only, as the stages'
// cost; an unknown cost is counted apart, never as $0.

interface Row {
  id: string;
  label: string;
  steps: number;
  tokens: TokenTotals;
  cost: number;
  unknown: number;
}

const COLUMNS: Column<Row>[] = [
  {
    id: "route",
    header: "Harness / model",
    cell: (row) => <span className="font-medium">{row.label}</span>,
    sort: (row) => row.label,
    className: "whitespace-nowrap",
  },
  {
    id: "steps",
    header: "Steps",
    cell: (row) => <CompactNumber value={row.steps} />,
    sort: (row) => row.steps,
    ...NUMBER,
  },
  ...tokenColumns<Row>((row) => row.tokens),
  {
    id: "cost",
    header: "Total known cost",
    hint: USAGE_HINTS.cost,
    cell: (row) => <CompactNumber value={row.cost} usd />,
    sort: (row) => row.cost,
    ...NUMBER,
  },
  {
    id: "unknown",
    header: "No cost reported",
    hint: "Steps whose harness reported no cost: unknown, never counted as $0.",
    cell: (row) =>
      row.unknown > 0 ? (
        <>
          <CompactNumber value={row.unknown} /> {row.unknown === 1 ? "step" : "steps"}
        </>
      ) : (
        "—"
      ),
    sort: (row) => row.unknown,
    ...NUMBER,
  },
];

function row(model: ModelUsage): Row {
  const label = [model.harness, model.model].filter(Boolean).join(" / ");
  return {
    id: `${model.harness ?? ""}/${model.model ?? ""}`,
    label: model.model ? label : `${label} (default model)`,
    steps: model.steps,
    tokens: model.tokens,
    cost: Number(model.cost_usd),
    unknown: model.cost_unknown_steps,
  };
}

/** The window's tokens per harness and served model, its total row the window's tokens. */
export function TokensTable({
  tokens,
  models,
}: {
  tokens: TokenTotals;
  models: readonly ModelUsage[];
}) {
  if (models.length === 0) {
    return <Empty title="No agent steps in this range" sketch="clock" size="small" />;
  }
  const rows = models.map(row);
  const footer: Row = {
    id: "total",
    label: "Total",
    steps: rows.reduce((sum, r) => sum + r.steps, 0),
    tokens,
    cost: rows.reduce((sum, r) => sum + r.cost, 0),
    unknown: rows.reduce((sum, r) => sum + r.unknown, 0),
  };
  return (
    <DataTable
      label="Tokens per harness and model"
      columns={COLUMNS}
      rows={rows}
      rowKey={(r) => r.id}
      footer={footer}
      minWidth="min-w-[56rem]"
    />
  );
}

/** The tokens section of a dashboard: the project overview's or a workflow's. */
export function TokensSection({
  insights,
}: {
  insights: Pick<Schemas["ProjectInsights"], "tokens" | "models">;
}) {
  return (
    <section aria-labelledby="insights-tokens" className="flex flex-col gap-2">
      <Heading id="insights-tokens" level="section">
        Tokens
      </Heading>
      <TokensTable tokens={insights.tokens} models={insights.models} />
    </section>
  );
}
