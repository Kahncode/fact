import { useQuery } from "@tanstack/react-query";

import { taskQuery } from "@/api/task-queries";
import { Page } from "@/components/page";
import { ErrorState, Loading } from "@/components/states";
import { TaskDetail } from "@/components/tasks/task-detail";
import { TasksList } from "@/components/tasks/tasks-list";
import type { TasksSearch } from "@/lib/tasks-search";

/** A project's Tasks tab at `/<project>/tasks`; the filters live in the URL. */
export function TasksPage({
  project,
  search,
  onSearchChange,
}: {
  project: string;
  search: TasksSearch;
  onSearchChange: (search: TasksSearch) => void;
}) {
  return (
    <Page title="Tasks">
      <TasksList project={project} search={search} onSearchChange={onSearchChange} />
    </Page>
  );
}

/** One task's page at `/<project>/tasks/<key>`. */
export function TaskPage({ project, taskKey }: { project: string; taskKey: string }) {
  const task = useQuery(taskQuery(project, taskKey));
  return (
    <Page title={task.data?.title ?? taskKey}>
      {task.isPending && <Loading label="Loading the task…" />}
      {task.isError && (
        <ErrorState message={`Could not load ${taskKey}.`} onRetry={() => void task.refetch()} />
      )}
      {task.data && <TaskDetail project={project} task={task.data} />}
    </Page>
  );
}
