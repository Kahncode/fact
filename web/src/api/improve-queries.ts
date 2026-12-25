import { queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api } from "@/api/client";
import { refusal } from "@/api/refusal";

// The Improve tab's reads and writes (docs/spec/experiments.md, The Improve tab): a project's
// benchmark tasks and their points, its experiments and their reports, its scorers. Every key starts with `runs`, so
// a run's change hint (a benchmark run ending, an analysis recording its report) reads them again.

/** How many benchmark tasks, experiments and scorers the project has: the Improve tab's sidebar, which shows no list. */
export function improveCountsQuery(project: string) {
  return queryOptions({
    queryKey: ["runs", "improve", project, "counts"],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/api/v1/projects/{project}/improve-counts", {
        params: { path: { project } },
      });
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
  });
}

export function benchmarksQuery(project: string) {
  return queryOptions({
    queryKey: ["runs", "improve", project, "benchmarks"],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/api/v1/projects/{project}/benchmarks", {
        params: { path: { project } },
      });
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
  });
}

/** How far the runs the benchmarks still have going are; null without any. */
export function benchmarkFillQuery(project: string) {
  return queryOptions({
    queryKey: ["runs", "improve", project, "benchmarks", "fill"],
    queryFn: async () => {
      const { data, error, response } = await api.GET(
        "/api/v1/projects/{project}/benchmarks/fill",
        { params: { path: { project } } },
      );
      if (!response.ok || data === undefined) throw refusal(error, response);
      return data;
    },
  });
}

export function benchmarkTaskQuery(project: string, key: string) {
  return queryOptions({
    queryKey: ["runs", "improve", project, "benchmarks", key],
    queryFn: async () => {
      const { data, error, response } = await api.GET(
        "/api/v1/projects/{project}/benchmarks/tasks/{key}",
        { params: { path: { project, key } } },
      );
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
  });
}

/** The task's `limit` newest points, oldest first, comparisons included. */
export function benchmarkPointsQuery(project: string, key: string, limit: number) {
  return queryOptions({
    queryKey: ["runs", "improve", project, "benchmarks", key, "points", limit],
    queryFn: async () => {
      const { data, error, response } = await api.GET(
        "/api/v1/projects/{project}/benchmarks/tasks/{key}/points",
        { params: { path: { project, key }, query: { limit } } },
      );
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
  });
}

export function experimentsQuery(project: string) {
  return queryOptions({
    queryKey: ["runs", "improve", project, "experiments"],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/api/v1/projects/{project}/experiments", {
        params: { path: { project } },
      });
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
  });
}

export function experimentQuery(project: string, name: string) {
  return queryOptions({
    queryKey: ["runs", "improve", project, "experiments", name],
    queryFn: async () => {
      const { data, error, response } = await api.GET(
        "/api/v1/projects/{project}/experiments/{name}",
        { params: { path: { project, name } } },
      );
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
  });
}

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

function useRefetchImprove(project: string) {
  const client = useQueryClient();
  return () => client.invalidateQueries({ queryKey: ["runs", "improve", project] });
}

/** Add task: a copy of a task of the project (`task_key`), or one written by hand (`title`, `body`, `base_sha`). */
export function useAddBenchmark(project: string) {
  const refetch = useRefetchImprove(project);
  return useMutation({
    mutationFn: async (
      add: { task_key: string } | { title: string; body: string; base_sha: Record<string, string> },
    ) => {
      // a copy takes its text, work type and complexity from the task; one written by hand the API's defaults
      const body = { body: "", work_type: "feature", complexity: "standard", ...add } as const;
      const { data, error, response } = await api.POST("/api/v1/projects/{project}/benchmarks", {
        params: { path: { project } },
        body,
      });
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: refetch,
  });
}

/** Delete: the task runs no more and leaves the list; its runs and results stay. */
export function useDeleteBenchmark(project: string, key: string) {
  const refetch = useRefetchImprove(project);
  return useMutation({
    mutationFn: async () => {
      const { data, error, response } = await api.DELETE(
        "/api/v1/projects/{project}/benchmarks/tasks/{key}",
        { params: { path: { project, key } } },
      );
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: refetch,
  });
}

/** Run: fill the current key's point of one benchmark task (`taskKey`), or of every one. */
export function useRunBenchmarks(project: string) {
  const refetch = useRefetchImprove(project);
  return useMutation({
    mutationFn: async (taskKey: string | undefined) => {
      const { data, error, response } = await api.POST(
        "/api/v1/projects/{project}/benchmarks/run",
        { params: { path: { project } }, body: { task_key: taskKey ?? null } },
      );
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: refetch,
  });
}

/** Compare: one point per variant of the experiment, its default included, on every benchmark task. */
export function useCompareBenchmarks(project: string) {
  const refetch = useRefetchImprove(project);
  return useMutation({
    mutationFn: async (experiment: string) => {
      const { data, error, response } = await api.POST(
        "/api/v1/projects/{project}/benchmarks/compare",
        { params: { path: { project } }, body: { experiment } },
      );
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: refetch,
  });
}

/** Analyze: score the experiment's runs left to score, then analyse it; its page shows the report once recorded. */
export function useAnalyzeExperiment(project: string, name: string) {
  const refetch = useRefetchImprove(project);
  return useMutation({
    mutationFn: async () => {
      const { data, error, response } = await api.POST(
        "/api/v1/projects/{project}/experiments/{name}/analyze",
        { params: { path: { project, name } } },
      );
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: refetch,
  });
}

/** Run on a task: a live run of the experiment's `variant` on the task a person picked. */
export function useRunExperiment(project: string, name: string) {
  const refetch = useRefetchImprove(project);
  return useMutation({
    mutationFn: async (body: { task_key: string; variant: string }) => {
      const { data, error, response } = await api.POST(
        "/api/v1/projects/{project}/experiments/{name}/runs",
        { params: { path: { project, name } }, body },
      );
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: refetch,
  });
}

/**
 * Ship (keeping `variant`) or Stop: start the project's AI edit seeded with the experiment's latest report.
 */
export function useDecideExperiment(project: string, name: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async ({
      decision,
      variant,
    }: {
      decision: "ship" | "stop";
      variant?: string | undefined;
    }) => {
      const path = { params: { path: { project, name } } };
      const { data, error, response } =
        decision === "ship"
          ? await api.POST("/api/v1/projects/{project}/experiments/{name}/ship", {
              ...path,
              body: { variant: variant ?? null },
            })
          : await api.POST("/api/v1/projects/{project}/experiments/{name}/stop", path);
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: () => client.invalidateQueries({ queryKey: ["runs"] }),
  });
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
