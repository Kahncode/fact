import type { Schemas } from "@/api/client";
import { DataTable } from "@/components/data-table";
import { RunDots } from "@/components/improve/benchmark-cells";
import { Change } from "@/components/improve/change";
import { COST, TIME, type Measure } from "@/components/improve/measures";
import { RelativeTime } from "@/components/relative-time";
import { changesText, type HistoryChange, type HistoryEntry } from "@/lib/benchmark-history";
import { change } from "@/lib/improve";
import type { Column } from "@/lib/table";

// A benchmark task's history (docs/spec/benchmarks.md, The Benchmarks view), newest first: what changed, the runs that
// followed, each a dot linking to its run, and what they measured with the change since the version before. A
// comparison's lines are its variants, each against the default's runs, with every version its runs ran on.

type Point = Schemas["PointOut"];

/** What changed, all of it, the workflow's version after its words. */
export function Changes({ changes }: { changes: readonly HistoryChange[] }) {
  return changes.map((each, index) => (
    <span key={`${each.label} ${each.version ?? ""}`}>
      {index > 0 && ", "}
      {each.label}
      {each.version && (
        <span className="font-mono text-xs text-muted-foreground"> {each.version}</span>
      )}
    </span>
  ));
}

function measured({ point, before }: HistoryEntry, measure: Measure) {
  const median = (of: Point | undefined) => of && measure.spread(of)?.median;
  const value = median(point);
  if (value === undefined) return "—";
  return (
    <span className="inline-flex items-baseline gap-1.5">
      {measure.format.value(value)}
      <Change fraction={change(median(before), value)} better={measure.better} />
    </span>
  );
}

function measureColumn(measure: Measure, item?: number): Column<HistoryEntry> {
  return {
    id: measure.id,
    header: measure.label,
    align: "right",
    className: "font-mono whitespace-nowrap",
    cell: (entry) => measured(entry, measure),
    ...(item !== undefined && { item }),
  };
}

const NUMBER: Column<HistoryEntry> = {
  id: "number",
  header: "#",
  className: "font-mono text-muted-foreground",
  cell: (entry) => entry.number ?? "–",
};

const WHAT: Column<HistoryEntry> = {
  id: "what",
  header: "What changed",
  cell: (entry) => <Changes changes={entry.changes} />,
  item: "title",
  itemCell: (entry) =>
    `${entry.number === undefined ? "" : `${String(entry.number)}. `}${changesText(entry.changes)}`,
};

const VARIANT: Column<HistoryEntry> = {
  id: "variant",
  header: "Variant",
  className: "font-mono",
  cell: (entry) => entry.point.variant,
  item: "title",
};

const VERSIONS: Column<HistoryEntry> = {
  id: "versions",
  header: "Ran on",
  className: "text-muted-foreground",
  cell: (entry) => (entry.changes.length > 0 ? <Changes changes={entry.changes} /> : "—"),
};

function columns(
  project: string,
  score: Measure | undefined,
  compared: boolean,
): Column<HistoryEntry>[] {
  return [
    ...(compared ? [VARIANT, VERSIONS] : [NUMBER, WHAT]),
    {
      id: "runs",
      header: "Runs",
      cell: ({ point }) => <RunDots project={project} runs={point.run_list ?? []} />,
      item: 0,
    },
    measureColumn(COST, 1),
    measureColumn(TIME, 2),
    ...(score ? [measureColumn(score)] : []),
    {
      id: "first",
      header: "First run",
      align: "right",
      className: "text-muted-foreground whitespace-nowrap",
      cell: ({ point }) => (
        <RelativeTime value={point.run_list?.[0]?.created_at ?? point.created_at} />
      ),
      item: 3,
    },
  ];
}

export function HistoryTable({
  project,
  entries,
  score,
  compared,
}: {
  project: string;
  /** Oldest first. */
  entries: readonly HistoryEntry[];
  /** The score shown beside cost and time, if the runs have any. */
  score: Measure | undefined;
  /** The lines are a comparison's: each says its variant. */
  compared: boolean;
}) {
  return (
    <DataTable
      label="History"
      columns={columns(project, score, compared)}
      rows={[...entries].reverse()}
      rowKey={(entry) => String(entry.point.id)}
      minWidth="min-w-[44rem]"
    />
  );
}
