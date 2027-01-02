import { useInfiniteQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import { comparisonsQuery, loadedRows } from "@/api/comparison-queries";
import { DataTable } from "@/components/data-table";
import {
  ComparisonChip,
  ResultLine,
  RunsDone,
  SetupTags,
} from "@/components/improve/comparison-parts";
import { LoadMore } from "@/components/load-more";
import { RelativeTime } from "@/components/relative-time";
import { ErrorState, Loading } from "@/components/states";
import { Section } from "@/components/ui/heading";
import { counted, setupNames, type ComparisonRow } from "@/lib/comparisons";
import type { Column } from "@/lib/table";

// An experiment's comparisons (docs/spec/benchmarks.md, The Comparisons view), on its page: newest first, those that
// ended included.

function columns(project: string): Column<ComparisonRow>[] {
  const link = (row: ComparisonRow) => ({
    "data-row-link": true,
    to: "/projects/$project/improve/comparisons/$id" as const,
    params: { project, id: String(row.id) },
    className: "hover:underline focus-visible:outline-none",
  });
  return [
    {
      id: "setups",
      header: "Setups",
      cell: (row) => (
        <Link {...link(row)}>
          <SetupTags comparison={row} />
        </Link>
      ),
      item: "title",
      itemCell: (row) => (
        <Link {...link(row)}>
          {setupNames(row).slice(1).join(", ")} against {row.reference}
        </Link>
      ),
    },
    {
      id: "tasks",
      header: "Tasks",
      align: "right",
      className: "font-mono",
      cell: (row) => row.tasks.length,
      item: 2,
      itemCell: (row) => counted(row.tasks.length, "task"),
    },
    {
      id: "state",
      header: "State",
      cell: (row) => <ComparisonChip state={row.state} size="sm" />,
      item: 0,
    },
    {
      id: "runs",
      header: "Runs done",
      align: "right",
      cell: (row) => <RunsDone comparison={row} />,
      item: 1,
      itemCell: (row) => (
        <>
          <RunsDone comparison={row} />
          &nbsp;runs
        </>
      ),
    },
    { id: "result", header: "Result", cell: (row) => <ResultLine comparison={row} /> },
    {
      id: "started",
      header: "Started",
      align: "right",
      className: "text-muted-foreground whitespace-nowrap",
      cell: (row) => <RelativeTime value={row.started_at} />,
      item: 3,
    },
  ];
}

export function ExperimentComparisons({
  project,
  experiment,
}: {
  project: string;
  experiment: string;
}) {
  const pages = useInfiniteQuery(comparisonsQuery(project, experiment));
  const rows = loadedRows(pages.data);
  return (
    <Section
      id="comparisons"
      title="Comparisons"
      count={pages.data ? (pages.data.pages.at(-1)?.total ?? 0) : undefined}
    >
      {pages.isPending && <Loading label="Loading the comparisons…" />}
      {pages.isError && !pages.data && (
        <ErrorState
          message="Could not load the comparisons."
          onRetry={() => void pages.refetch()}
        />
      )}
      {pages.data && rows.length === 0 && (
        <p className="text-sm text-muted-foreground">
          Compare runs the variants on past tasks, with no effect outside the runs.
        </p>
      )}
      {rows.length > 0 && (
        <>
          <DataTable
            label="Comparisons"
            columns={columns(project)}
            rows={rows}
            rowKey={(row) => String(row.id)}
            linked
            minWidth="min-w-[40rem]"
          />
          <LoadMore pages={pages} />
        </>
      )}
    </Section>
  );
}
