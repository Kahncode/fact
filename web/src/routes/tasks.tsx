import { useQuery } from "@tanstack/react-query";

import { taskQuery } from "@/api/task-queries";
import { Page } from "@/components/page";
import { PAGE_CLASSES } from "@/lib/page";
import { cn } from "@/lib/utils";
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

/** One task's page at `/<project>/tasks/<key>`; its header is the task's own (`TaskDetail`). */
export function TaskPage({ project, taskKey }: { project: string; taskKey: string }) {
  const task = useQuery(taskQuery(project, taskKey));
  return (
    // One task: its main column and sidebar together, centred, never stretched apart on a wide window.
    <main className={cn("mx-auto flex max-w-7xl flex-col gap-6 py-6 sm:py-8", PAGE_CLASSES.wide)}>
      {task.isPending && <Loading label="Loading the task…" />}
      {task.isError && (
        <ErrorState message={`Could not load ${taskKey}.`} onRetry={() => void task.refetch()} />
      )}
      {task.data && <TaskDetail project={project} task={task.data} />}
    </main>
  );
}
