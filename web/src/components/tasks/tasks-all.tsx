import { useQuery } from "@tanstack/react-query";
import { useMemo } from "react";

import { tasksQuery, type Task } from "@/api/task-queries";
import { DataTable } from "@/components/data-table";
import { ErrorState, Loading, NoMatch } from "@/components/states";
import { indexTasks, taskColumns } from "@/components/tasks/task-columns";
import { SearchNotice, TasksToolbar } from "@/components/tasks/task-filters";
import {
  hasFilters,
  matchesSearch,
  showsClosed,
  sortTasks,
  type TasksSearch,
} from "@/lib/tasks-search";

// The Tasks tab's All tasks view (docs/spec/11-ui-and-notifications.md, Pages, refined: Tasks): every task of fact's
// copy (the task mirror), open or closed, in the same table as the Queue view (its columns, plus each task's other
// labels), under a toolbar of search, Open / Closed toggle and filters, all in the URL. A whole row opens fact's page
// of the task.

/** The labels the tasks carry, for the Label filter. */
function allLabels(tasks: readonly Task[]): string[] {
  return [...new Set(tasks.flatMap((task) => task.labels))].sort();
}

export function AllTasks({
  project,
  search,
  onSearchChange,
}: {
  project: string;
  search: TasksSearch;
  onSearchChange: (search: TasksSearch) => void;
}) {
  const tasks = useQuery(tasksQuery(project, "all"));
  const index = useMemo(() => indexTasks(tasks.data ?? []), [tasks.data]);
  const matching = (tasks.data ?? []).filter((task) => matchesSearch(task, search));
  const closed = matching.filter((task) => task.state === "closed");
  const open = matching.filter((task) => task.state !== "closed");
  const showClosed = showsClosed(search);
  const shown = sortTasks(showClosed ? closed : open, search.sort);
  const counts = tasks.data && { open: open.length, closed: closed.length };
  return (
    <div className="flex flex-col gap-3">
      <TasksToolbar
        search={search}
        counts={counts}
        labels={allLabels(tasks.data ?? [])}
        onChange={onSearchChange}
      />
      <SearchNotice project={project} search={search} />
      {tasks.isPending && <Loading label="Loading the tasks…" />}
      {tasks.isError && (
        <ErrorState message="Could not load the tasks." onRetry={() => void tasks.refetch()} />
      )}
      {tasks.data && shown.length === 0 && (
        <NoMatch
          title={showClosed ? "No closed task matches." : "No open task matches."}
          onClear={
            hasFilters(search)
              ? () => {
                  onSearchChange({ view: search.view, closed: search.closed });
                }
              : undefined
          }
        />
      )}
      {shown.length > 0 && (
        <DataTable
          label={showClosed ? "Closed tasks" : "Open tasks"}
          columns={taskColumns(project, { labels: true, index })}
          rows={shown}
          rowKey={(task) => task.key}
          rowProps={(task) => ({ "data-task": task.key })}
          linked
          minWidth="min-w-[56rem]"
        />
      )}
      <p className="text-xs text-muted-foreground">
        <span className="font-medium text-foreground">Planning</span>: a planning session is open on
        the task. <span className="font-medium text-foreground">Idea</span>: it needs planning, and
        no session is open.
      </p>
    </div>
  );
}
