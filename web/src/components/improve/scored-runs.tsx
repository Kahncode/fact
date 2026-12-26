import { useInfiniteQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { loadedRuns, scoredRunsQuery } from "@/api/scorer-queries";
import { DataTable } from "@/components/data-table";
import { LinkifiedText } from "@/components/linkified-text";
import { TaskLink } from "@/components/links";
import { LoadMore } from "@/components/load-more";
import { RelativeTime } from "@/components/relative-time";
import { ErrorState, Loading } from "@/components/states";
import { Section } from "@/components/ui/heading";
import { Segmented } from "@/components/ui/segmented";
import { formatScore } from "@/lib/improve";
import { SCORED_ORDERS, type ScoredOrder } from "@/lib/scorer-search";
import { sentence } from "@/lib/format";
import type { Column } from "@/lib/table";
import { shortKey } from "@/lib/task-key";

// The runs a scorer gave one of its scores (docs/spec/experiments.md, The Improve tab), the latest, the lowest or the
// highest first, a page at a time: each with its task, its value, why (a judge's note, whole) and when. A row opens the
// run, its task's number the task.

type Run = Schemas["ScoredRun"];

const SEGMENTS = SCORED_ORDERS.map((id) => ({ id, label: sentence(id) }));

function RunLink({ project, run }: { project: string; run: Run }) {
  return (
    <Link
      data-row-link
      to="/projects/$project/runs/$runId"
      params={{ project, runId: run.run_id }}
      className="hover:underline focus-visible:outline-none"
    >
      {run.task_title ?? `Run ${run.run_id.slice(0, 8)}`}
    </Link>
  );
}

const WHY: Column<Run> = {
  id: "why",
  header: "Why",
  className: "min-w-64 whitespace-pre-line wrap-anywhere",
  cell: (run) => run.note && <LinkifiedText text={run.note} />,
  item: 3,
};

function columns(project: string, why: boolean): Column<Run>[] {
  return [
    {
      id: "task",
      header: "Task",
      cell: (run) => (
        <span className="flex flex-wrap items-center gap-x-1.5">
          <TaskLink project={project} taskKey={run.task_key} url={run.task_url} short />
          <RunLink project={project} run={run} />
        </span>
      ),
      item: "title",
      itemCell: (run) => <RunLink project={project} run={run} />,
    },
    {
      id: "score",
      header: "Score",
      align: "right",
      className: "font-mono font-bold",
      cell: (run) => <b className="font-mono font-bold">{formatScore(run.value)}</b>,
      item: 0,
    },
    {
      id: "key",
      header: "Task",
      itemOnly: true,
      cell: (run) => (
        <Link
          to="/projects/$project/tasks/$key"
          params={{ project, key: run.task_key }}
          className="font-mono hover:underline"
        >
          {shortKey(run.task_key)}
        </Link>
      ),
      item: 1,
    },
    ...(why ? [WHY] : []),
    {
      id: "scored",
      header: "Scored",
      align: "right",
      className: "text-muted-foreground whitespace-nowrap",
      cell: (run) => <RelativeTime value={run.recorded_at} />,
      item: 2,
    },
  ];
}

export function ScoredRuns({
  project,
  scorer,
  score,
  order,
  onOrder,
}: {
  project: string;
  scorer: string;
  score: string;
  order: ScoredOrder;
  onOrder: (order: ScoredOrder) => void;
}) {
  const pages = useInfiniteQuery(scoredRunsQuery(project, scorer, score, order));
  const runs = pages.data && loadedRuns(pages.data);
  return (
    <Section
      id="scored-runs"
      title="Scored runs"
      count={pages.data?.pages.at(-1)?.total}
      actions={<Segmented label="Order" segments={SEGMENTS} value={order} onChange={onOrder} />}
    >
      {pages.isPending && <Loading label="Loading the scored runs…" />}
      {pages.isError && (
        <ErrorState
          message="Could not load the scored runs"
          error={pages.error}
          onRetry={() => void pages.refetch()}
        />
      )}
      {runs && (
        <>
          <DataTable
            label="Scored runs"
            columns={columns(
              project,
              runs.some((run) => run.note),
            )}
            rows={runs}
            rowKey={(run) => run.run_id}
            linked
            rowKeys="Scored runs"
            minWidth="min-w-[36rem]"
          />
          <LoadMore pages={pages} />
        </>
      )}
    </Section>
  );
}
