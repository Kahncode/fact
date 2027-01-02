import { useInfiniteQuery, useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { loadedTasks, taskLabelsQuery, taskPagesQuery } from "@/api/task-list-queries";
import { DataTable } from "@/components/data-table";
import { LoadMore } from "@/components/load-more";
import { RelativeTime } from "@/components/relative-time";
import { ErrorState, Loading, NoMatch } from "@/components/states";
import { TaskCell } from "@/components/tasks/task-bits";
import { keyItem, runTotalsText } from "@/components/tasks/task-item-columns";
import { TaskItemTitle } from "@/components/tasks/task-item-title";
import { SearchNotice, TasksToolbar } from "@/components/tasks/task-filters";
import { RunTotalsCell } from "@/components/tasks/task-totals";
import { StatusDot } from "@/components/ui/status-dot";
import type { Column } from "@/lib/table";
import { useReadingTasksContext } from "@/lib/reading-tasks";
import { taskStatus } from "@/lib/task-status";
import { hasFilters, type TasksSearch } from "@/lib/tasks-search";
import { useSettledFilters } from "@/lib/use-settled-filters";

// Finished (docs/spec/ui-home.md, Home; Tasks, Finished): the tasks their tracker closed, newest closed
// first, in a table like the Tasks page's: the task, its project across projects, how it closed (Merged, else its
// state: Done, Dropped or Closed, `@/lib/task-status`), its priority, its runs' totals (machine time, never total time, and the known cost) and when it closed.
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
      cell: (entry) => entry.task.priority,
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
  const filters = useSettledFilters(search, true);
  const pages = useInfiniteQuery(taskPagesQuery(project, filters));
  const labels = useQuery(taskLabelsQuery(project));
  const reading = useReadingTasksContext();
  const tasks = loadedTasks(pages.data);
  return (
    <div className="flex flex-col gap-3">
      <TasksToolbar
        search={search}
        counts={undefined}
        labels={labels.data ?? []}
        onChange={onSearchChange}
        finished
      />
      <SearchNotice project={project} search={search} />
      {pages.isPending && <Loading label="Loading the finished tasks…" />}
      {pages.isError && !pages.data && (
        <ErrorState
          message="Could not load the finished tasks"
          error={pages.error}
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
      {pages.data && tasks.length > 0 && (
        <p className="text-sm text-muted-foreground">
          <span className="font-mono">{pages.data.pages.at(-1)?.total}</span> finished
        </p>
      )}
      {tasks.length > 0 && (
        <FinishedTable rows={tasks.map((task) => ({ project, task }))} across={false} />
      )}
      <LoadMore pages={pages} />
    </div>
  );
}
