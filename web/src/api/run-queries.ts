import { queryOptions } from "@tanstack/react-query";

import { api } from "@/api/client";
import { answered, retryUnrefused } from "@/api/refusal";
import { openRunsPoll, RUN_STATUS_POLL_MS } from "@/lib/refresh-times";
import { runsKey } from "@/api/runs-key";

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
    queryKey: runsKey("detail", runId),
    queryFn: () =>
      answered(
        api.GET("/api/v1/runs/{run_id}", {
          params: { path: { run_id: runId } },
        }),
        "could not load the run",
      ),
    retry: retryUnrefused,
    refetchInterval: ({ state }) => openRunsPoll([state.data], false),
  });
}

/**
 * The moves any run of this run's workflow version made (docs/spec/ui-runs.md, Where the shape comes from), read once a
 * page load: no change hint names its key, so the graph's layout never changes under the reader.
 */
export function runMovesQuery(runId: string, enabled: boolean) {
  return queryOptions({
    queryKey: ["run-moves", runId],
    queryFn: () =>
      answered(
        api.GET("/api/v1/runs/{run_id}/moves", {
          params: { path: { run_id: runId } },
        }),
        "could not load the workflow's moves",
      ),
    enabled,
    staleTime: Infinity,
    gcTime: 0,
  });
}

/** The run's scores (docs/spec/experiments.md, Measures): named numbers its scorers wrote. */
export function runScoresQuery(runId: string) {
  return queryOptions({
    queryKey: runsKey("scores", runId),
    queryFn: () =>
      answered(
        api.GET("/api/v1/runs/{run_id}/scores", {
          params: { path: { run_id: runId } },
        }),
        "could not load the run's scores",
      ),
  });
}

/** The workflow's own view: the open gate, why it waits, the instructions still queued. Only while it runs. */
export function liveStatusQuery(runId: string, active: boolean) {
  return queryOptions({
    queryKey: runsKey("status", runId),
    queryFn: () =>
      answered(
        api.GET("/api/v1/runs/{run_id}/status", {
          params: { path: { run_id: runId } },
        }),
        "could not read the run's status",
      ),
    enabled: active,
    retry: false,
    // an instruction shows delivered once a session takes it, which sends no hint
    refetchInterval: active ? RUN_STATUS_POLL_MS : false,
  });
}

/** Every run of the run's task, newest first; through its project's own list (public with it) once that is known. */
export function taskRunsQuery(taskKey: string, project: string | undefined) {
  return queryOptions({
    queryKey: runsKey("task", project, taskKey),
    queryFn: async () => {
      const query = { task_key: taskKey };
      return answered(
        project
          ? api.GET("/api/v1/projects/{project}/runs", {
              params: { path: { project }, query },
            })
          : api.GET("/api/v1/runs", { params: { query } }),
        "could not load the task's runs",
      );
    },
  });
}

/** An artifact as text, such as a step's changes. */
export function artifactTextQuery(key: string) {
  return queryOptions({
    queryKey: runsKey("artifact", key),
    queryFn: () =>
      answered(
        api.GET("/api/v1/artifacts/{key}", {
          params: { path: { key } },
          parseAs: "text",
        }),
        `could not load ${key}`,
      ),
    staleTime: Infinity, // never changes once written
  });
}
