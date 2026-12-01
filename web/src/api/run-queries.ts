import { queryOptions } from "@tanstack/react-query";

import { api } from "@/api/client";

// The run page's reads. Every key starts with `runs`, so a run change hint refetches them, and a step hint
// its own run's (`@/lib/live-updates`).

const LIVE_STATUS_MS = 10_000; // queued instructions leave once a session takes them, which sends no hint

export function runQuery(runId: string) {
  return queryOptions({
    queryKey: ["runs", "detail", runId],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/runs/{run_id}", {
        params: { path: { run_id: runId } },
      });
      if (error) {
        throw new Error("could not load the run", { cause: error });
      }
      return data;
    },
  });
}

/** The workflow's own view: the open gate, why it waits, the instructions still queued. Only while it runs. */
export function liveStatusQuery(runId: string, active: boolean) {
  return queryOptions({
    queryKey: ["runs", "status", runId],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/runs/{run_id}/status", {
        params: { path: { run_id: runId } },
      });
      if (error) {
        throw new Error("could not read the run's status", { cause: error });
      }
      return data;
    },
    enabled: active,
    retry: false,
    refetchInterval: active ? LIVE_STATUS_MS : false,
  });
}

/** Every run of the run's task, newest first. */
export function taskRunsQuery(taskKey: string, project: string | undefined) {
  return queryOptions({
    queryKey: ["runs", "task", project, taskKey],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/runs", {
        params: { query: project ? { task_key: taskKey, project } : { task_key: taskKey } },
      });
      if (error) {
        throw new Error("could not load the task's runs", { cause: error });
      }
      return data;
    },
  });
}

/** An artifact as text, such as the handoff note of a stopped run. */
export function artifactTextQuery(key: string) {
  return queryOptions({
    queryKey: ["runs", "artifact", key],
    queryFn: async () => {
      const { data, response } = await api.GET("/api/v1/artifacts/{key}", {
        params: { path: { key } },
        parseAs: "text",
      });
      if (!response.ok || data === undefined) {
        throw new Error(`could not load ${key}: ${String(response.status)}`);
      }
      return data;
    },
    staleTime: Infinity, // a note never changes once written
  });
}
