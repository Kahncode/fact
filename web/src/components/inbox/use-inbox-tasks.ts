import { useQueries, useQuery, type UseQueryResult } from "@tanstack/react-query";

import { projectsQuery } from "@/api/queries";
import { tasksQuery, type Task } from "@/api/task-queries";
import type { InboxRow } from "@/components/inbox/model";

/** Every listed task by lower-cased key; defined once, so `useQueries` keeps the map until a list changes. */
function byKey(lists: UseQueryResult<Task[]>[]): ReadonlyMap<string, Task> {
  const found = new Map<string, Task>();
  for (const list of lists) {
    for (const task of list.data ?? []) found.set(task.key.toLowerCase(), task);
  }
  return found;
}

/**
 * The tasks the inbox's rows are about, from fact's copy of each project's tasks (the mirror's list, closed ones too:
 * History holds them): a row's title and priority. A row whose task the mirror does not hold shows its own title.
 */
export function useInboxTasks(rows: readonly InboxRow[]) {
  const projects = useQuery(projectsQuery);
  const ids = new Set(rows.map((row) => row.items[0]?.project_id));
  const names = (projects.data ?? []).filter((p) => ids.has(p.id)).map((p) => p.name);
  const tasks = useQueries({
    queries: names.map((name) => tasksQuery(name, "all")),
    combine: byKey,
  });
  return (row: InboxRow): Task | undefined =>
    row.taskKey ? tasks.get(row.taskKey.toLowerCase()) : undefined;
}
