import { keepPreviousData, useQueries, useQuery, type UseQueryResult } from "@tanstack/react-query";

import { projectsQuery } from "@/api/queries";
import { tasksByKeyQuery } from "@/api/task-list-queries";
import type { Task } from "@/api/task-queries";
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
 * The tasks the inbox's rows are about, from fact's copy of each project's tasks (the mirror's rows, closed ones too:
 * History holds them): a row's title and priority. A row whose task the mirror does not hold shows its own title. One
 * project's rows (`project`) read its tasks alone, with no list of every project (a public view's visitor has none).
 */
export function useInboxTasks(rows: readonly InboxRow[], project?: string) {
  const projects = useQuery({ ...projectsQuery, enabled: project === undefined });
  const keysOf = (id?: number) =>
    rows.flatMap((row) =>
      row.taskKey && (id === undefined || row.items[0]?.project_id === id) ? [row.taskKey] : [],
    );
  const lists = project
    ? [{ name: project, keys: keysOf() }]
    : (projects.data ?? []).map((p) => ({ name: p.name, keys: keysOf(p.id) }));
  const tasks = useQueries({
    queries: lists
      .filter((list) => list.keys.length > 0)
      .map((list) => ({
        ...tasksByKeyQuery(list.name, list.keys),
        placeholderData: keepPreviousData, // the rows changed: their titles stay while the tasks are read again
      })),
    combine: byKey,
  });
  return (row: InboxRow): Task | undefined =>
    row.taskKey ? tasks.get(row.taskKey.toLowerCase()) : undefined;
}
