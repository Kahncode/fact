import { useInfiniteQuery } from "@tanstack/react-query";
import { useEffect, useRef } from "react";

import type { Schemas } from "@/api/client";
import { finishedPagesQuery, type FinishedFilters } from "@/api/finished-queries";
import { DataTable } from "@/components/data-table";
import { RelativeTime } from "@/components/relative-time";
import { ErrorState, Loading, NoMatch } from "@/components/states";
import { Priority, TaskCell } from "@/components/tasks/task-bits";
import { keyItem, runTotalsText } from "@/components/tasks/task-item-columns";
import { TaskItemTitle } from "@/components/tasks/task-item-title";
import { SearchNotice, TasksToolbar } from "@/components/tasks/task-filters";
import { RunTotalsCell } from "@/components/tasks/task-totals";
import { Button } from "@/components/ui/button";
import { StatusDot } from "@/components/ui/status-dot";
import type { Column } from "@/lib/table";
import { useReadingTasksContext } from "@/lib/reading-tasks";
import { labelChoices } from "@/lib/task-labels";
import { taskStatus } from "@/lib/task-status";
import { hasFilters, type TasksSearch } from "@/lib/tasks-search";
import { useSettled } from "@/lib/use-settled";

// Finished (docs/spec/ui-home.md, Home; Tasks, Finished): the tasks their tracker closed, newest closed
// first, in a table like the Tasks page's: the task, its project across projects, how it closed (Merged, else its
// state: Done, Dropped or Closed, `@/lib/task-status`), its priority, its runs' totals (machine time, never wall time, and the known cost) and when it closed.
// The Tasks page's Finished view searches and filters them in the API and loads the next page as you scroll; Home shows
// the few closed last (`HomeFinished`).

type Task = Schemas["TaskOut"];

/** How the task closed: merged when its last run's PRs were, else its state (Done, Dropped or Closed). */
function outcome(task: Task): string {
  if (task.last_run?.prs?.some((pr) => pr.state === "merged")) return "Merged";
  return taskStatus(task).label;
}

export interface Finished {
  project: string;
  task: Task;
}

/** Its columns, in the API's order (newest closed first): a page loaded is not the whole list, so none sorts. */
function columns(across: boolean): Column<Finished>[] {
  const project: Column<Finished> = {
    id: "project",
    header: "Project",
    cell: (entry) => <span className="text-muted-foreground">{entry.project}</span>,
    item: 6,
  };
  return [
    {
      id: "task",
      header: "Task",
      cell: (entry) => <TaskCell project={entry.project} task={entry.task} />,
      item: "title",
      itemCell: (entry) => <TaskItemTitle project={entry.project} task={entry.task} />,
    },
    keyItem((entry) => entry.task),
    ...(across ? [project] : []),
    {
      id: "outcome",
      header: "Outcome",
      cell: (entry) => <span className="whitespace-nowrap">{outcome(entry.task)}</span>,
      item: 1,
      itemCell: ({ task }) => (
        <span className="inline-flex items-center gap-1.5">
          <StatusDot status={taskStatus(task).tone} />
          {outcome(task)}
        </span>
      ),
    },
    {
      id: "priority",
      header: "Priority",
      cell: (entry) => <Priority task={entry.task} />,
      item: 3,
    },
    {
      id: "runs",
      header: "Runs",
      cell: (entry) => <RunTotalsCell totals={entry.task.totals} />,
      item: 5,
      itemCell: (entry) => runTotalsText(entry.task.totals),
    },
    {
      id: "closed",
      header: "Closed",
      cell: (entry) =>
        entry.task.closed_at && (
          <span className="whitespace-nowrap text-muted-foreground">
            <RelativeTime value={entry.task.closed_at} />
          </span>
        ),
      item: 4,
    },
  ];
}

/** The finished tasks' table; `across` adds the Project column. */
export function FinishedTable({ rows, across }: { rows: readonly Finished[]; across: boolean }) {
  return (
    <DataTable
      label="Finished"
      columns={columns(across)}
      rows={rows}
      rowKey={(entry) => `${entry.project}:${entry.task.key}`}
      rowProps={(entry) => ({ "data-task": entry.task.key })}
      linked
      minWidth="min-w-[48rem]"
    />
  );
}

function filtersOf(search: TasksSearch): FinishedFilters {
  const { text, label, type, complexity, priority } = search;
  const filters = { text, label, type, complexity, priority };
  return Object.fromEntries(Object.entries(filters).filter(([, value]) => value !== undefined));
}

/** Calls `onVisible` whenever the returned element scrolls into view (a list's end, to load its next page). */
function useWhenVisible(onVisible: () => void) {
  const target = useRef<HTMLDivElement>(null);
  const latest = useRef(onVisible);
  useEffect(() => {
    latest.current = onVisible;
  });
  useEffect(() => {
    const element = target.current;
    if (!element || typeof IntersectionObserver === "undefined") return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((entry) => entry.isIntersecting)) latest.current();
      },
      { rootMargin: "400px" },
    );
    observer.observe(element);
    return () => {
      observer.disconnect();
    };
  }, []);
  return target;
}

/** One row per task: a task closing while you scroll moves the pages by one, repeating a task on the next. */
function unique(tasks: readonly Task[]): Task[] {
  const seen = new Set<string>();
  return tasks.filter((task) => {
    if (seen.has(task.key)) return false;
    seen.add(task.key);
    return true;
  });
}

/** The Tasks page's Finished view: search and filters (in the URL), then every closed task, a page at a time. */
export function FinishedView({
  project,
  search,
  onSearchChange,
}: {
  project: string;
  search: TasksSearch;
  onSearchChange: (search: TasksSearch) => void;
}) {
  const settled = JSON.parse(useSettled(JSON.stringify(filtersOf(search)))) as FinishedFilters;
  const pages = useInfiniteQuery(finishedPagesQuery(project, settled));
  const reading = useReadingTasksContext();
  const tasks = unique(pages.data?.pages.flat() ?? []);
  const more = () => {
    if (pages.hasNextPage && !pages.isFetchingNextPage) void pages.fetchNextPage();
  };
  const end = useWhenVisible(more);
  return (
    <div className="flex flex-col gap-3">
      <TasksToolbar
        search={search}
        counts={undefined}
        labels={labelChoices(tasks, search.label)}
        onChange={onSearchChange}
        finished
      />
      <SearchNotice project={project} search={search} />
      {pages.isPending && <Loading label="Loading the finished tasks…" />}
      {pages.isError && !pages.data && (
        <ErrorState
          message="Could not load the finished tasks."
          onRetry={() => void pages.refetch()}
        />
      )}
      {pages.data && tasks.length === 0 && !reading && (
        <NoMatch
          title="No finished task matches."
          onClear={
            hasFilters(search)
              ? () => {
                  onSearchChange({ view: search.view });
                }
              : undefined
          }
        />
      )}
      {tasks.length > 0 && (
        <FinishedTable rows={tasks.map((task) => ({ project, task }))} across={false} />
      )}
      <div ref={end} className="flex justify-center">
        {pages.isFetchingNextPage && <Loading label="Loading more…" />}
        {pages.hasNextPage && !pages.isFetchingNextPage && (
          <Button variant="secondary" size="sm" onClick={more}>
            Load more
          </Button>
        )}
      </div>
    </div>
  );
}
