import { queryOptions } from "@tanstack/react-query";

import { api } from "@/api/client";
import { rangeStart } from "@/lib/insights";

// Home's reads (docs/spec/11-ui-and-notifications.md, Home) beside the ones it shares with other pages. The keys start
// with the kind of row they show, so the stream's hints refetch them (`@/lib/live-updates`): the finished tasks
// under `tasks`, as a run ending changes them.

const ACTIVE_LIMIT = 20;

/** Every project's numbers together over the last 7 UTC days, today included: Home at `/`. */
export const weekInsightsQuery = queryOptions({
  queryKey: ["insights", "all", "7d"],
  queryFn: async () => {
    const { data, error } = await api.GET("/api/v1/insights", {
      params: { query: { from: rangeStart("7d", new Date()).toISOString() } },
    });
    if (error) {
      throw new Error("could not load the insights", { cause: error });
    }
    return data;
  },
});

/** The runs in progress (queued, running or waiting), of one project or every one; the API lists them first. */
export function activeRunsQuery(project: string | undefined) {
  return queryOptions({
    queryKey: ["runs", "active", project ?? null],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/runs", {
        params: { query: { limit: ACTIVE_LIMIT, ...(project && { project }) } },
      });
      if (error) {
        throw new Error("could not load the runs", { cause: error });
      }
      return data.filter((run) => run.status !== "finished");
    },
  });
}

/**
 * The project's tasks its tracker closed since `since` (completed or not planned), each with its totals over its runs;
 * newest first. `since` is a day's start, so the key holds through the day.
 */
export function finishedTasksQuery(project: string, since: Date) {
  const closedSince = since.toISOString();
  return queryOptions({
    queryKey: ["tasks", project, "finished", closedSince],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/projects/{project}/tasks", {
        params: { path: { project }, query: { scope: "closed", closed_since: closedSince } },
      });
      if (error) {
        throw new Error(`could not load the finished tasks of ${project}`, { cause: error });
      }
      return data;
    },
  });
}
