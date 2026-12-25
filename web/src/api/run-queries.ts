import { queryOptions } from "@tanstack/react-query";

import { api } from "@/api/client";
import { RUN_STATUS_POLL_MS } from "@/lib/refresh-times";

// The run page's reads. Every key starts with `runs`, so a run change hint refetches them, and a step hint
// its own run's (`@/lib/refresh-groups`).

/** A step's output files: its log and, for an agent step, its transcript (fact's events) and raw transcript. */
export type OutputName = "log" | "transcript" | "raw_transcript";

/** A step attempt, as its output is read: the run, the stage and the attempt. */
export interface StepAttempt {
  run_id: string;
  stage_id: string;
  attempt: number;
}

/**
 * The one path the UI reads a step attempt's log or transcript through, signed in or not: an output stream from byte
 * `offset` (`@/lib/output-stream`). A visitor of a public project who is not signed in gets every line scrubbed.
 */
export function stepOutputUrl(step: StepAttempt, name: OutputName, offset: number): string {
  const path = [
    "/api/v1/runs",
    encodeURIComponent(step.run_id),
    "stages",
    encodeURIComponent(step.stage_id),
    "attempts",
    String(step.attempt),
    "output",
    name,
    "stream",
  ].join("/");
  return `${path}?offset=${String(offset)}`;
}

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

/**
 * The moves any run of this run's workflow version made (docs/spec/ui-runs.md, Where the shape comes from), read once a
 * page load: no change hint names its key, so the graph's layout never changes under the reader.
 */
export function runMovesQuery(runId: string, enabled: boolean) {
  return queryOptions({
    queryKey: ["run-moves", runId],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/runs/{run_id}/moves", {
        params: { path: { run_id: runId } },
      });
      if (error) {
        throw new Error("could not load the workflow's moves", { cause: error });
      }
      return data;
    },
    enabled,
    staleTime: Infinity,
    gcTime: 0,
  });
}

/** The run's scores (docs/spec/experiments.md, Measures): named numbers its scorers wrote. */
export function runScoresQuery(runId: string) {
  return queryOptions({
    queryKey: ["runs", "scores", runId],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/runs/{run_id}/scores", {
        params: { path: { run_id: runId } },
      });
      if (error) {
        throw new Error("could not load the run's scores", { cause: error });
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
    // an instruction shows delivered once a session takes it, which sends no hint
    refetchInterval: active ? RUN_STATUS_POLL_MS : false,
  });
}

/** Every run of the run's task, newest first; through its project's own list (public with it) once that is known. */
export function taskRunsQuery(taskKey: string, project: string | undefined) {
  return queryOptions({
    queryKey: ["runs", "task", project, taskKey],
    queryFn: async () => {
      const query = { task_key: taskKey };
      const { data, error } = project
        ? await api.GET("/api/v1/projects/{project}/runs", {
            params: { path: { project }, query },
          })
        : await api.GET("/api/v1/runs", { params: { query } });
      if (error) {
        throw new Error("could not load the task's runs", { cause: error });
      }
      return data;
    },
  });
}

/** An artifact as text, such as a run's handoff note. */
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
