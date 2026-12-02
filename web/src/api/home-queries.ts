import { queryOptions } from "@tanstack/react-query";

import { api } from "@/api/client";

// Home's reads (docs/spec/11-ui-and-notifications.md, Home) beside the ones it shares with other pages. The keys start
// with the sort of row they show, so the stream's hints refetch them (`@/lib/live-updates`). The finished
// tasks are read in `@/api/finished-queries`.

const ACTIVE_LIMIT = 20;

/**
 * The runs in progress (queued, running or waiting), of one project (its own list, public with it) or every one; the
 * API lists them first.
 */
export function activeRunsQuery(project: string | undefined) {
  return queryOptions({
    queryKey: ["runs", "active", project ?? null],
    queryFn: async () => {
      const query = { limit: ACTIVE_LIMIT };
      const { data, error } = project
        ? await api.GET("/api/v1/projects/{project}/runs", {
            params: { path: { project }, query },
          })
        : await api.GET("/api/v1/runs", { params: { query } });
      if (error) {
        throw new Error("could not load the runs", { cause: error });
      }
      return data.filter((run) => run.status !== "finished");
    },
  });
}
