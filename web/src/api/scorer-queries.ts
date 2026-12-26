import {
  infiniteQueryOptions,
  queryOptions,
  useMutation,
  type InfiniteData,
} from "@tanstack/react-query";

import { api, type Schemas } from "@/api/client";
import { useRefetchImprove } from "@/api/improve-queries";
import { refusal } from "@/api/refusal";
import type { ScoredOrder } from "@/lib/scorer-search";

// A project's scorers, and what a scorer's page reads (docs/spec/experiments.md, Scorers): the scorer, one of its scores
// per week, and the runs it scored a page at a time. Their keys start as the Improve tab's others do
// (`improve-queries.ts`).

export function scorersQuery(project: string) {
  return queryOptions({
    queryKey: ["runs", "improve", project, "scorers"],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/api/v1/projects/{project}/scorers", {
        params: { path: { project } },
      });
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
  });
}

/** The project has no such scorer: asking again answers the same. */
export class NoScorerError extends Error {}

export function scorerQuery(project: string, name: string) {
  return queryOptions({
    queryKey: ["runs", "improve", project, "scorers", name],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/api/v1/projects/{project}/scorers/{name}", {
        params: { path: { project, name } },
      });
      if (response.status === 404) throw new NoScorerError(refusal(error, response).message);
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    retry: (failures, error) => !(error instanceof NoScorerError) && failures < 3,
  });
}

/** Each week of the last 90 days, oldest first, with its live runs' median, lowest and highest `score`. */
export function scoreWeeksQuery(project: string, name: string, score: string) {
  return queryOptions({
    queryKey: ["runs", "improve", project, "scorers", name, "weeks", score],
    queryFn: async () => {
      const { data, error, response } = await api.GET(
        "/api/v1/projects/{project}/scorers/{name}/weeks",
        { params: { path: { project, name }, query: { score } } },
      );
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
  });
}

/** How many scored runs a page of them holds. */
export const SCORED_PAGE = 30;

/** The runs that have the scorer's `score`, in `order`, a page at a time. */
export function scoredRunsQuery(project: string, name: string, score: string, order: ScoredOrder) {
  return infiniteQueryOptions({
    queryKey: ["runs", "improve", project, "scorers", name, "runs", score, order],
    queryFn: async ({ pageParam }) => {
      const { data, error, response } = await api.GET(
        "/api/v1/projects/{project}/scorers/{name}/runs",
        {
          params: {
            path: { project, name },
            query: { score, order, limit: SCORED_PAGE, offset: pageParam },
          },
        },
      );
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    initialPageParam: 0,
    getNextPageParam: (last, pages) => {
      const next = pages.length * SCORED_PAGE;
      return next < last.total ? next : undefined;
    },
  });
}

/** The scored runs loaded, one row each: a run scored while you scroll shifts the pages, repeating one on the next. */
export function loadedRuns(data: InfiniteData<Schemas["ScoredRunPage"]>): Schemas["ScoredRun"][] {
  const found = new Map(
    data.pages.flatMap((page) => page.runs).map((run) => [run.run_id, run] as const),
  );
  return [...found.values()];
}

/** Score past runs: the scorer's current version scores the runs that ended from `start` to `end`. */
export function useScorePastRuns(project: string) {
  const refetch = useRefetchImprove(project);
  return useMutation({
    mutationFn: async ({ scorer, start, end }: { scorer: string; start: Date; end: Date }) => {
      const { data, error, response } = await api.POST(
        "/api/v1/projects/{project}/scorers/{name}/score",
        {
          params: { path: { project, name: scorer } },
          body: { start: start.toISOString(), end: end.toISOString() },
        },
      );
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: refetch,
  });
}
