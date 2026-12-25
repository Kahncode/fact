import { Link } from "@tanstack/react-router";

import { DataTable } from "@/components/data-table";
import { RelativeTime } from "@/components/relative-time";
import { StatusBadge } from "@/components/runs/run-bits";
import type { BenchmarkRunRow as Row } from "@/lib/benchmark-history";
import { formatDuration, formatUsd } from "@/lib/format";
import type { Column } from "@/lib/table";

// A benchmark task's runs, newest first, each with what it ran on: the Runs tab of its page, and all it has to show
// while its first runs go.

function columns(project: string): Column<Row>[] {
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
    {
      id: "time",
      header: "Machine time",
      align: "right",
      className: "font-mono whitespace-nowrap",
      cell: (row) => (started(row) ? formatDuration(row.run.machine_seconds) : "—"),
      item: 1,
    },
    {
      id: "cost",
      header: "Cost",
      align: "right",
      className: "font-mono whitespace-nowrap",
      cell: (row) => (started(row) ? formatUsd(row.run.cost_usd) : "—"),
      item: 2,
    },
    {
      id: "created",
      header: "Queued",
      align: "right",
      className: "text-muted-foreground whitespace-nowrap",
      cell: ({ run }) => <RelativeTime value={run.created_at} />,
      item: 3,
    },
  ];
}

export function BenchmarkRuns({ project, rows }: { project: string; rows: readonly Row[] }) {
  return (
    <DataTable
      label="Runs"
      columns={columns(project)}
      rows={rows}
      rowKey={({ run }) => run.id}
      linked
      rowKeys="Benchmark runs"
      minWidth="min-w-[36rem]"
    />
  );
}
