import { queryOptions } from "@tanstack/react-query";

import { api } from "@/api/client";
import { rangeStart } from "@/lib/insights";

// Home's reads (docs/spec/11-ui-and-notifications.md, Home) beside the ones it shares with other pages. The keys start
// with the kind of row they show, so the stream's hints refetch them (`@/lib/live-updates`): the scheduler's preview
// under `tasks`, as a run starting or ending changes what is up next.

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
 * What the scheduler serves next (every project's): the runs asking for a slot, oldest first, which it serves before
 * any new task, then the ready tasks in the order it would start them, and why each waits.
 */
export const upNextQuery = queryOptions({
  queryKey: ["tasks", "up-next"],
  queryFn: async () => {
    const { data, response } = await api.GET("/api/v1/scheduler/preview");
    if (!response.ok || !data) {
      throw new Error(`could not load what is up next: ${String(response.status)}`);
    }
    return { requests: data.requests ?? [], tasks: data.tasks ?? [] };
  },
});
