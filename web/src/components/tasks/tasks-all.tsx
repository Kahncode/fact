import { useInfiniteQuery, useQuery } from "@tanstack/react-query";

import {
  loadedTasks,
  taskLabelsQuery,
  taskPagesQuery,
  type TaskPages,
} from "@/api/task-list-queries";
import { DataTable } from "@/components/data-table";
import { LoadMore } from "@/components/load-more";
import { ErrorState, Loading, NoMatch } from "@/components/states";
import { taskColumns } from "@/components/tasks/task-columns";
import { SearchNotice, TasksToolbar } from "@/components/tasks/task-filters";
import { useReadingTasksContext } from "@/lib/reading-tasks";
import { hasFilters, showsClosed, type TasksSearch } from "@/lib/tasks-search";
import { useSettledFilters } from "@/lib/use-settled-filters";

// The Tasks tab's All tasks view (docs/spec/ui-tasks.md, All tasks: Tasks): every task of fact's
// copy (the task mirror), open or closed, in the same table as the Queue view (its columns, plus each task's other
// labels), under a toolbar of search, Open / Closed toggle and filters, all in the URL. The API filters, orders and
// counts them, and gives a page at a time as you scroll. A whole row opens fact's page of the task.

interface AllTasksProps {
  project: string;
  search: TasksSearch;
  onSearchChange: (search: TasksSearch) => void;
}

function TasksTable({
  project,
  search,
  onSearchChange,
  pages,
}: AllTasksProps & { pages: TaskPages }) {
  const reading = useReadingTasksContext();
  const showClosed = showsClosed(search);
  const shown = loadedTasks(pages.data);
  if (pages.isPending) return <Loading label="Loading the tasks…" />;
  if (!pages.data) {
    return (
      <ErrorState
        message="Could not load the tasks"
        error={pages.error}
        onRetry={() => void pages.refetch()}
      />
    );
  }
  if (shown.length === 0) {
    if (reading) return null;
    const clear = () => {
      onSearchChange({ view: search.view, closed: search.closed });
    };
    return (
      <NoMatch
        title={showClosed ? "No closed task matches." : "No open task matches."}
        onClear={hasFilters(search) ? clear : undefined}
      />
    );
  }
  return (
    <>
      <DataTable
        label={showClosed ? "Closed tasks" : "Open tasks"}
        columns={taskColumns(project, { labels: true })}
        rows={shown}
        rowKey={(task) => task.key}
        rowProps={(task) => ({ "data-task": task.key })}
        linked
        minWidth="min-w-[56rem]"
      />
      <LoadMore pages={pages} />
    </>
  );
}

export function AllTasks(props: AllTasksProps) {
  const { project, search, onSearchChange } = props;
  const pages = useInfiniteQuery(taskPagesQuery(project, useSettledFilters(search)));
  const labels = useQuery(taskLabelsQuery(project));
  return (
    <div className="flex flex-col gap-3">
      <TasksToolbar
        search={search}
        counts={pages.data?.pages.at(-1)}
        labels={labels.data ?? []}
        onChange={onSearchChange}
      />
      <SearchNotice project={project} search={search} />
      <TasksTable {...props} pages={pages} />
      <p className="text-xs text-muted-foreground">
        <span className="font-medium text-foreground">Planning</span>: a planning session is open on
        the task. <span className="font-medium text-foreground">Idea</span>: it needs planning, and
        no session is open.
      </p>
    </div>
  );
}
