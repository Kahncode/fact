import { Link } from "@tanstack/react-router";

import { useProjectPools } from "@/api/pool-queries";
import { DataTable } from "@/components/data-table";
import { RelativeTime } from "@/components/relative-time";
import { StatusBadge } from "@/components/runs/run-bits";
import type { BenchmarkRunRow as Row } from "@/lib/benchmark-history";
import { formatDuration, formatUsd } from "@/lib/format";
import { poolName } from "@/lib/runners";
import type { Column } from "@/lib/table";

// A benchmark task's runs, newest first, each with what it ran on, its pool when the project or these runs have several: the Runs tab of its page, and all it has to show
// while its first runs go.

const POOL: Column<Row> = {
  id: "pool",
  header: "Pool",
  className: "font-mono",
  cell: ({ run }) => (run.pool ? poolName(run.pool) : "—"),
  item: 1,
};

function columns(project: string, pools: boolean): Column<Row>[] {
  const started = ({ run }: Row) => run.status !== "queued";
  return [
    {
      id: "status",
      header: "Status",
      cell: ({ run }) => (
        <Link
          data-row-link
          to="/projects/$project/runs/$runId"
          params={{ project, runId: run.id }}
          className="hover:underline focus-visible:outline-none"
        >
          <StatusBadge run={{ status: run.status, outcome: run.outcome ?? null }} />
        </Link>
      ),
      item: "title",
    },
    { id: "what", header: "What changed", cell: (row) => row.what, item: 0 },
    ...(pools ? [POOL] : []),
    {
      id: "time",
      header: "Machine time",
      align: "right",
      className: "font-mono whitespace-nowrap",
      cell: (row) => (started(row) ? formatDuration(row.run.machine_seconds) : "—"),
      item: 2,
    },
    {
      id: "cost",
      header: "Cost",
      align: "right",
      className: "font-mono whitespace-nowrap",
      cell: (row) => (started(row) ? formatUsd(row.run.cost_usd) : "—"),
      item: 3,
    },
    {
      id: "created",
      header: "Queued",
      align: "right",
      className: "text-muted-foreground whitespace-nowrap",
      cell: ({ run }) => <RelativeTime value={run.created_at} />,
      item: 4,
    },
  ];
}

export function BenchmarkRuns({ project, rows }: { project: string; rows: readonly Row[] }) {
  // a reader is not given the project's pools, so the runs' own count too
  const ranOn = new Set(rows.flatMap(({ run }) => run.pool ?? []));
  const several = useProjectPools(project).length > 1 || ranOn.size > 1;
  return (
    <DataTable
      label="Runs"
      columns={columns(project, several)}
      rows={rows}
      rowKey={({ run }) => run.id}
      linked
      rowKeys="Benchmark runs"
      minWidth="min-w-[36rem]"
    />
  );
}
