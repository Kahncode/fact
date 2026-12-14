import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { DataTable } from "@/components/data-table";
import { RelativeTime } from "@/components/relative-time";
import { Tag } from "@/components/ui/chip";
import { formatDuration, formatUsd } from "@/lib/format";
import { runtimeLabels, shortVersion } from "@/lib/improve";
import type { Column } from "@/lib/table";

// A benchmark task's points (docs/spec/21-experiments-and-benchmarks.md, Benchmarks), newest first: the key each ran
// (config version, fact version, and the variant a comparison forced), how full it is and how its runs went, the
// median of each measure and score, what ran behind the harness (recorded, not keyed) and when it was made, with a link
// to each of its runs.

type Point = Schemas["PointOut"];

function median(spread: Schemas["PointSpread"] | null | undefined, format: (v: number) => string) {
  return spread ? format(spread.median) : "—";
}

function scoreColumns(points: readonly Point[]): Column<Point>[] {
  const names = [...new Set(points.flatMap((point) => Object.keys(point.scores ?? {})))].sort();
  return names.map((name) => ({
    id: `score-${name}`,
    header: name,
    align: "right",
    className: "font-mono",
    cell: (point) => median(point.scores?.[name], (value) => value.toFixed(2)),
  }));
}

function columns(project: string, points: readonly Point[], compared: boolean): Column<Point>[] {
  return [
    ...(compared
      ? [{ id: "variant", header: "Variant", cell: (point: Point) => <Tag>{point.variant}</Tag> }]
      : []),
    {
      id: "config",
      header: "Config",
      className: "font-mono",
      cell: (point) => shortVersion(point.config_version),
    },
    { id: "fact", header: "fact", className: "font-mono", cell: (point) => point.fact_version },
    {
      id: "runs",
      header: "Runs",
      hint: "The runs that ended, of the repetitions the point holds; those going on after a +.",
      align: "right",
      className: "font-mono whitespace-nowrap",
      cell: (point) =>
        `${String(point.runs)}/${String(point.repetitions)}${point.running ? ` +${String(point.running)}` : ""}`,
    },
    {
      id: "succeeded",
      header: "Succeeded",
      align: "right",
      className: "font-mono",
      cell: (point) => point.succeeded,
    },
    {
      id: "cost",
      header: "Cost",
      align: "right",
      className: "font-mono",
      cell: (point) => median(point.cost_usd, formatUsd),
    },
    {
      id: "time",
      header: "Machine time",
      align: "right",
      className: "font-mono whitespace-nowrap",
      cell: (point) => median(point.machine_seconds, formatDuration),
    },
    ...scoreColumns(points),
    {
      id: "runtime",
      header: "Ran on",
      hint: "What the harness reported (its CLI version, the served model): recorded, not part of the point's key.",
      cell: (point) => (
        <span className="flex flex-wrap gap-1">
          {runtimeLabels(point).map((label) => (
            <Tag key={label} muted>
              {label}
            </Tag>
          ))}
        </span>
      ),
    },
    {
      id: "run-pages",
      header: "Run pages",
      cell: (point) => (
        <span className="flex flex-wrap gap-2">
          {(point.run_ids ?? []).map((runId, index) => (
            <Link
              key={runId}
              to="/projects/$project/runs/$runId"
              params={{ project, runId }}
              className="font-mono text-xs text-sage-ink hover:underline"
            >
              #{index + 1}
            </Link>
          ))}
        </span>
      ),
    },
    {
      id: "filled",
      header: "Made",
      align: "right",
      className: "text-muted-foreground whitespace-nowrap",
      cell: (point) => <RelativeTime value={point.created_at} />,
    },
  ];
}

export function PointsTable({
  project,
  points,
  compared,
}: {
  project: string;
  points: readonly Point[];
  /** The points are a comparison's: each says its variant. */
  compared: boolean;
}) {
  return (
    <DataTable
      label="Points"
      columns={columns(project, points, compared)}
      rows={[...points].reverse()}
      rowKey={(point) => String(point.id)}
      minWidth="min-w-[56rem]"
    />
  );
}
