import { useInfiniteQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { comparisonRunsQuery, loadedRows } from "@/api/comparison-queries";
import { DataTable } from "@/components/data-table";
import { TaskLink } from "@/components/links";
import { LoadMore } from "@/components/load-more";
import { RelativeTime } from "@/components/relative-time";
import { StatusBadge } from "@/components/runs/run-bits";
import { ErrorState, Loading } from "@/components/states";
import { Section } from "@/components/ui/heading";
import { formatDuration, formatUsd } from "@/lib/format";
import { shortVersion } from "@/lib/improve";
import { shortKey } from "@/lib/task-key";
import type { Column } from "@/lib/table";

// A comparison's runs, newest first (docs/spec/benchmarks.md, Its runs), each with the version it ran on; one done
// before the comparison, and one that counts in no result, says so.

type Run = Schemas["ComparedRun"];
type Task = Schemas["ComparedTask"];

const NOT_COUNTED: Record<Schemas["NotCounted"], string> = {
  stopped: "Counts in no result",
  task_left_out: "Counts in no result: its task is left out",
};

function noteOf(run: Run): string {
  return [
    run.before && "Done before this comparison",
    run.not_counted && NOT_COUNTED[run.not_counted],
  ]
    .filter(Boolean)
    .join(". ");
}

function columns(project: string, tasks: readonly Task[]): Column<Run>[] {
  const taskOf = (run: Run) => tasks.find((task) => task.key === run.task_key);
  const started = (run: Run) => run.status !== "queued";
  return [
    {
      id: "status",
      header: "Status",
      cell: (run) => (
        <span className="flex flex-col items-start">
          <Link
            data-row-link
            to="/projects/$project/runs/$runId"
            params={{ project, runId: run.id }}
            className="hover:underline focus-visible:outline-none"
          >
            <StatusBadge run={{ status: run.status, outcome: run.outcome ?? null }} />
          </Link>
          {noteOf(run) && (
            <span className="text-xs font-normal text-muted-foreground">{noteOf(run)}</span>
          )}
        </span>
      ),
      item: "title",
    },
    {
      id: "task",
      header: "Task",
      cell: (run) => {
        const task = taskOf(run);
        if (task?.copied_from)
          return <TaskLink project={project} taskKey={task.copied_from} short />;
        return task?.title ?? shortKey(run.task_key);
      },
      item: 0,
    },
    {
      id: "variant",
      header: "Variant",
      className: "font-mono",
      cell: (run) => run.variant,
      item: 1,
    },
    {
      id: "version",
      header: "Workflow version",
      className: "font-mono text-muted-foreground",
      cell: (run) => (run.config_version ? shortVersion(run.config_version) : "—"),
    },
    {
      id: "time",
      header: "Machine time",
      align: "right",
      className: "font-mono whitespace-nowrap",
      cell: (run) => (started(run) ? formatDuration(run.machine_seconds) : "—"),
      item: 2,
    },
    {
      id: "cost",
      header: "Cost",
      align: "right",
      className: "font-mono whitespace-nowrap",
      cell: (run) => (started(run) ? formatUsd(run.cost_usd) : "—"),
      item: 3,
    },
    {
      id: "ended",
      header: "Ended",
      align: "right",
      className: "text-muted-foreground whitespace-nowrap",
      cell: (run) => (run.ended_at ? <RelativeTime value={run.ended_at} /> : "—"),
      item: 4,
      itemCell: (run) => run.ended_at && <RelativeTime value={run.ended_at} />,
    },
  ];
}

export function ComparisonRuns({
  project,
  id,
  tasks,
}: {
  project: string;
  id: number;
  tasks: readonly Task[];
}) {
  const pages = useInfiniteQuery(comparisonRunsQuery(project, id));
  const rows = loadedRows(pages.data);
  if (pages.data && rows.length === 0) return null; // the result says there are none yet
  return (
    <Section id="runs" title="Runs" count={pages.data?.pages.at(-1)?.total}>
      {pages.isPending && <Loading label="Loading its runs…" />}
      {pages.isError && !pages.data && (
        <ErrorState message="Could not load its runs." onRetry={() => void pages.refetch()} />
      )}
      {rows.length > 0 && (
        <>
          <DataTable
            label="Runs"
            columns={columns(project, tasks)}
            rows={rows}
            rowKey={(run) => run.id}
            linked
            rowKeys="Comparison runs"
            minWidth="min-w-[44rem]"
          />
          <LoadMore pages={pages} />
        </>
      )}
    </Section>
  );
}
