import {
  infiniteQueryOptions,
  queryOptions,
  type InfiniteData,
  type UseInfiniteQueryResult,
} from "@tanstack/react-query";

import { api, type Schemas } from "@/api/client";
import { answered } from "@/api/refusal";
import type { paths } from "@/api/schema";
import { LABELS_STALE_MS, openRunsPoll, RUNNER_POLL_MS, SAFETY_NET_MS } from "@/lib/refresh-times";
import { otherLabels } from "@/lib/task-labels";

// The Tasks tab's lists (docs/spec/ui-tasks.md, Views): the API filters, orders, counts and pages them, and the page
// loads `TASKS_PAGE` rows at a time. The keys start with `tasks`, so a run hint on the stream refetches them (a run
// starting or ending changes a task's state and last run).

type Task = Schemas["TaskOut"];
type TaskPage = Schemas["TaskPage"];
export type QueueGroup = Schemas["QueueGroup"];
/** What the list takes: its filters and its order (`fact.api.task_filter`). */
export type TaskFilters = Omit<
  NonNullable<paths["/api/v1/projects/{project}/tasks"]["get"]["parameters"]["query"]>,
  "limit" | "offset"
>;

/** How many tasks a page of a list holds: the most the API gives. */
export const TASKS_PAGE = 30;

async function readPage(project: string, filters: TaskFilters, offset = 0, limit = TASKS_PAGE) {
  return answered(
    api.GET("/api/v1/projects/{project}/tasks", {
      params: { path: { project }, query: { ...filters, limit, offset } },
    }),
    `could not load the tasks of ${project}`,
  );
}

/** The project's tasks matching `filters`, a page at a time. */
export function taskPagesQuery(project: string, filters: TaskFilters) {
  return infiniteQueryOptions({
    queryKey: ["tasks", project, "pages", filters],
    queryFn: ({ pageParam }) => readPage(project, filters, pageParam),
    initialPageParam: 0,
    getNextPageParam: (last, pages) => {
      const next = pages.length * TASKS_PAGE;
      return next < last.total ? next : undefined;
    },
    refetchInterval: ({ state }) =>
      openRunsPoll(
        state.data?.pages.flatMap((page) => page.tasks.map((task) => task.last_run)) ?? [],
        SAFETY_NET_MS,
      ),
  });
}

export type TaskPages = UseInfiniteQueryResult<InfiniteData<TaskPage>>;

/** The tasks loaded, one row each: a task moving while you scroll shifts the pages, repeating one on the next. */
export function loadedTasks(data: InfiniteData<TaskPage> | undefined): Task[] {
  const found = new Map<string, Task>();
  for (const task of data?.pages.flatMap((page) => page.tasks) ?? []) {
    if (!found.has(task.key)) found.set(task.key, task);
  }
  return [...found.values()];
}

/** The first `limit` tasks matching `filters`, with how many match: a card's few rows. */
export function firstTasksQuery(project: string, filters: TaskFilters, limit: number) {
  return queryOptions({
    queryKey: ["tasks", project, "first", filters, limit],
    queryFn: () => readPage(project, filters, 0, limit),
  });
}

/** The project's scheduled tasks, every one: they are few. */
export function scheduledTasksQuery(project: string) {
  return queryOptions({
    queryKey: ["tasks", project, "scheduled"],
    queryFn: async () => {
      const found: Task[] = [];
      for (;;) {
        const page = await readPage(project, { scheduled: true }, found.length);
        found.push(...page.tasks);
        if (page.tasks.length === 0 || found.length >= page.total) return found;
      }
    },
  });
}

/** The tasks of `keys` the mirror holds, open or closed. */
export function tasksByKeyQuery(project: string, keys: readonly string[]) {
  const wanted = [...new Set(keys.map((key) => key.toLowerCase()))].sort();
  const chunks = Array.from({ length: Math.ceil(wanted.length / TASKS_PAGE) }, (_, at) =>
    wanted.slice(at * TASKS_PAGE, (at + 1) * TASKS_PAGE),
  );
  return queryOptions({
    queryKey: ["tasks", project, "keys", wanted],
    queryFn: async () => {
      const pages = await Promise.all(
        chunks.map((key) => readPage(project, { scope: "all", key })),
      );
      return pages.flatMap((page) => page.tasks);
    },
    enabled: wanted.length > 0,
  });
}

/** The Queue view's groups, each with its count, and what holds the whole project. */
export function queueQuery(project: string) {
  return queryOptions({
    queryKey: ["tasks", project, "queue"],
    queryFn: () =>
      answered(
        api.GET("/api/v1/projects/{project}/task-queue", {
          params: { path: { project } },
        }),
        `could not load the queue of ${project}`,
      ),
    // its groups tell the paused runs from the running ones
    refetchInterval: ({ state }) => {
      const going = state.data?.groups.some(
        ({ group, count }) => count > 0 && (group === "running" || group === "paused"),
      );
      return going ? RUNNER_POLL_MS : SAFETY_NET_MS;
    },
  });
}

/** The Label filter's choices: the labels the project's tasks carry that no other filter covers. */
export function taskLabelsQuery(project: string) {
  return queryOptions({
    queryKey: ["task-labels", project], // not under `tasks`: a run changes no label, so its hints read none again
    queryFn: async () => {
      const data = await answered(
        api.GET("/api/v1/projects/{project}/task-labels", {
          params: { path: { project } },
        }),
        `could not load the labels of ${project}`,
      );
      return otherLabels(data);
    },
    staleTime: LABELS_STALE_MS,
  });
}
