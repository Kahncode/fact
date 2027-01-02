import {
  infiniteQueryOptions,
  queryOptions,
  useMutation,
  useQueryClient,
  type InfiniteData,
} from "@tanstack/react-query";

import { api, type Schemas } from "@/api/client";
import { refusal } from "@/api/refusal";
import { runsKey } from "@/api/runs-key";

// The reads and writes of comparisons (docs/spec/benchmarks.md, Comparisons). Every key starts with `runs`, as the rest
// of the Improve tab's (`improve-queries.ts`), so each run of a comparison that starts or ends reads them again.

export type ComparisonAsk = Schemas["ComparisonAsk"];
/** What decides how many runs a comparison makes: which setup is the reference does not. */
export type PreviewAsk = Omit<ComparisonAsk, "reference">;

const PAGE = 50;

interface Listed<T> {
  rows: T[];
  total: number;
}

function listed<T>(rows: T[], response: Response): Listed<T> {
  return { rows, total: Number(response.headers.get("X-Total-Count") ?? rows.length) };
}

/** Where the next page starts; undefined once every row is there. */
function nextOffset(last: Listed<unknown>, pages: readonly Listed<unknown>[]): number | undefined {
  const read = pages.reduce((sum, page) => sum + page.rows.length, 0);
  return last.rows.length > 0 && read < last.total ? read : undefined;
}

/** The rows loaded, one each: one added while you scroll shifts the pages, repeating a row on the next. */
export function loadedRows<T extends { id: string | number }>(
  data: InfiniteData<Listed<T>> | undefined,
): T[] {
  const rows = data?.pages.flatMap((page) => page.rows) ?? [];
  return [...new Map(rows.map((row) => [row.id, row])).values()];
}

/** The project's comparisons, or one `experiment`'s, newest first, a page at a time. */
export function comparisonsQuery(project: string, experiment?: string) {
  return infiniteQueryOptions({
    queryKey: runsKey("improve", project, "comparisons", { experiment }),
    queryFn: async ({ pageParam }) => {
      const { data, error, response } = await api.GET("/api/v1/projects/{project}/comparisons", {
        params: {
          path: { project },
          query: { limit: PAGE, offset: pageParam, ...(experiment && { experiment }) },
        },
      });
      if (!response.ok || !data) throw refusal(error, response);
      return listed(data, response);
    },
    initialPageParam: 0,
    getNextPageParam: nextOffset,
  });
}

export function comparisonQuery(project: string, id: number) {
  return queryOptions({
    queryKey: runsKey("improve", project, "comparisons", id),
    queryFn: async () => {
      const { data, error, response } = await api.GET(
        "/api/v1/projects/{project}/comparisons/{comparison_id}",
        { params: { path: { project, comparison_id: id } } },
      );
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
  });
}

/** The comparison's runs, newest first, a page at a time. */
export function comparisonRunsQuery(project: string, id: number) {
  return infiniteQueryOptions({
    queryKey: runsKey("improve", project, "comparisons", id, "runs"),
    queryFn: async ({ pageParam }) => {
      const { data, error, response } = await api.GET(
        "/api/v1/projects/{project}/comparisons/{comparison_id}/runs",
        {
          params: {
            path: { project, comparison_id: id },
            query: { limit: PAGE, offset: pageParam },
          },
        },
      );
      if (!response.ok || !data) throw refusal(error, response);
      return listed(data, response);
    },
    initialPageParam: 0,
    getNextPageParam: nextOffset,
  });
}

/** What starting `ask` would run, by the API; for someone signed in alone. A refusal is its answer: never retried. */
export function comparisonPreviewQuery(project: string, ask: PreviewAsk) {
  const { setups = [], ...rest } = ask;
  return queryOptions({
    queryKey: runsKey("improve", project, "comparison-preview", ask),
    queryFn: async () => {
      const { data, error, response } = await api.GET(
        "/api/v1/projects/{project}/comparison-preview",
        {
          params: {
            path: { project },
            query: { ...rest, setups: setups.map(({ variant, pool }) => `${variant}@${pool}`) },
          },
        },
      );
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    retry: false,
  });
}

/** Start: only the runs it misses are run. */
export function useStartComparison(project: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (ask: ComparisonAsk) => {
      const { data, error, response } = await api.POST("/api/v1/projects/{project}/comparisons", {
        params: { path: { project } },
        body: ask,
      });
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: () => client.invalidateQueries({ queryKey: runsKey("improve", project) }),
  });
}

/** Analyze: score the comparison's runs left to score, then report on it; its page shows the report once recorded. */
export function useAnalyzeComparison(project: string, id: number) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const { data, error, response } = await api.POST(
        "/api/v1/projects/{project}/comparisons/{comparison_id}/analyze",
        { params: { path: { project, comparison_id: id } } },
      );
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: () => client.invalidateQueries({ queryKey: runsKey("improve", project) }),
  });
}

/** Stop comparison: nothing more starts, and its runs in progress are stopped. */
export function useStopComparison(project: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (id: number) => {
      const { data, error, response } = await api.POST(
        "/api/v1/projects/{project}/comparisons/{comparison_id}/stop",
        { params: { path: { project, comparison_id: id } } },
      );
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    // read again when refused too: the comparison may be stopped while one of its runs could not be
    onSettled: () => client.invalidateQueries({ queryKey: runsKey("improve", project) }),
  });
}
