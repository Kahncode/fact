import { infiniteQueryOptions, queryOptions } from "@tanstack/react-query";

import { api } from "@/api/client";

// The finished tasks' reads (docs/spec/11-ui-and-notifications.md, Home; Tasks, Finished): the tasks their tracker
// closed, newest closed first, as the API pages them (`limit`, `offset`). The keys start with `tasks`, so a run hint
// on the stream refetches them (a run ending closes its task).

/** How many tasks a page of the Finished view holds. */
export const FINISHED_PAGE = 30;

/** The filters the Finished view sends to the API (the Tasks page's search's, those set). */
export interface FinishedFilters {
  text?: string;
  label?: string;
  type?: string;
  complexity?: string;
  priority?: string;
  /** Only the drafts (New task's). */
  draft?: boolean;
}

async function closedTasks(
  project: string,
  query: FinishedFilters & { limit: number; offset?: number },
) {
  const { data, error } = await api.GET("/api/v1/projects/{project}/tasks", {
    params: { path: { project }, query: { scope: "closed", ...query } },
  });
  if (error) {
    throw new Error(`could not load the finished tasks of ${project}`, { cause: error });
  }
  return data;
}

/** The project's `limit` tasks closed last: Home's Finished. */
export function latestFinishedQuery(project: string, limit: number) {
  return queryOptions({
    queryKey: ["tasks", project, "finished", "latest", limit],
    queryFn: () => closedTasks(project, { limit }),
  });
}

/** The project's closed tasks matching `filters`, a page at a time: the Tasks page's Finished view. */
export function finishedPagesQuery(project: string, filters: FinishedFilters) {
  return infiniteQueryOptions({
    queryKey: ["tasks", project, "finished", "pages", filters],
    queryFn: ({ pageParam }) =>
      closedTasks(project, { ...filters, limit: FINISHED_PAGE, offset: pageParam }),
    initialPageParam: 0,
    getNextPageParam: (last, pages) =>
      last.length < FINISHED_PAGE ? undefined : pages.length * FINISHED_PAGE,
  });
}
