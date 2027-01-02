import { queryOptions } from "@tanstack/react-query";

import { api } from "@/api/client";
import { answered } from "@/api/refusal";
import { openRunsPoll, SAFETY_NET_MS } from "@/lib/refresh-times";
import { runsKey } from "@/api/runs-key";

// Home's reads (docs/spec/ui-home.md, Home) beside the ones it shares with other pages. The keys start
// with the sort of row they show, so the stream's hints refetch them (`@/lib/live-updates`). The finished
// tasks are read in `@/api/finished-queries`.

const ACTIVE_LIMIT = 20;

/**
 * The runs in progress (queued, running or waiting), of one project (its own list, public with it) or every one; the
 * API lists them first.
 */
export function activeRunsQuery(project: string | undefined) {
  return queryOptions({
    queryKey: runsKey("active", project ?? null),
    queryFn: async () => {
      const query = { limit: ACTIVE_LIMIT };
      const data = await answered(
        project
          ? api.GET("/api/v1/projects/{project}/runs", {
              params: { path: { project }, query },
            })
          : api.GET("/api/v1/runs", { params: { query } }),
        "could not load the runs",
      );
      return data.filter((run) => run.status !== "finished");
    },
    refetchInterval: ({ state }) => openRunsPoll(state.data ?? [], SAFETY_NET_MS),
  });
}
