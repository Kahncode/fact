import { HttpResponse } from "msw";
import { useState } from "react";

import type { Schemas } from "@/api/client";
import { RunPage } from "@/routes/run";
import { serveOutput } from "@/test/output";
import { http, server } from "@/test/server";

export function step(fields: Partial<Schemas["StepOut"]>): Schemas["StepOut"] {
  return {
    id: "s1",
    run_id: "r1",
    stage_id: "implement",
    name: null,
    executor: "agent",
    attempt: 1,
    status: "finished",
    outcome: "passed",
    harness: "claude-code",
    model: "sonnet",
    queued_at: null,
    started_at: "2026-11-01T10:00:00Z",
    ended_at: "2026-11-01T10:10:00Z",
    wait_seconds: 0,
    tokens_in: 1000,
    tokens_out: 100,
    cache_read_tokens: 0,
    cache_write_tokens: 0,
    cost_usd: "0.4",
    usage_partial: false,
    turns: 12,
    peak_context_tokens: null,
    log_ref: null,
    transcript_ref: null,
    changes_ref: null,
    inputs: null,
    outputs: null,
    ...fields,
  };
}

export const RUN: Schemas["RunDetail"] = {
  id: "r1",
  workflow_id: "run-gh-12-1",
  project_id: 1,
  task_key: "gh:o/r#12",
  task_title: "Run detail page",
  task_url: "https://github.com/o/r/issues/12",
  temporal_url: "http://localhost:8233/namespaces/default/workflows/run-gh-12-1",
  workflow_type: "standard",
  status: "running",
  outcome: null,
  complexity: null,
  trigger: "manual",
  started_by: "person",
  worker_version: "abc+def",
  home_sha: null,
  fact_version: "0.4.0",
  config_version: null,
  created_at: "2026-11-01T10:00:00Z",
  started_at: "2026-11-01T10:00:00Z",
  ended_at: null,
  machine_seconds: 1500,
  human_wait_seconds: 0,
  tokens_in: 3000,
  tokens_out: 300,
  cache_read_tokens: 0,
  cache_write_tokens: 0,
  cost_usd: "1.2",
  cost_unknown_steps: 0,
  human_touches: 0,
  outputs: [],
  prs: [],
  handoff_note: null,
  can_benchmark: false,
  manifest: [
    {
      id: "implement",
      label: "Implement",
      executor: "agent",
      place: "main_path",
      hidden_until_started: false,
    },
    {
      id: "checks",
      label: "Checks",
      executor: "shell",
      place: "main_path",
      hidden_until_started: false,
      loops_to: "implement",
    },
  ],
  steps: [
    step({ id: "s1" }),
    step({
      id: "s2",
      stage_id: "checks",
      executor: "shell",
      harness: null,
      outcome: "failed_checks",
      started_at: "2026-11-01T10:10:00Z",
      ended_at: "2026-11-01T10:12:00Z",
    }),
    step({
      id: "s3",
      attempt: 2,
      model: "opus",
      status: "running",
      outcome: null,
      started_at: "2026-11-01T10:12:00Z",
      ended_at: null,
    }),
  ],
};

/**
 * The run's API; `steering` is every instruction the status query lists, with where it is, one sent here added queued.
 * The POSTs received are returned.
 */
export function serve(steering: Schemas["SteeringStatus"][] = []) {
  const posts: { path: string; body: unknown }[] = [];
  server.use(
    http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json(RUN)),
    http.get("/api/v1/runs/{run_id}/moves", ({ response }) => response(200).json([])),
    http.get("/api/v1/runs/{run_id}/status", ({ response }) =>
      response(200).json({ stage: "implement", attempt: 2, steering: [...steering] }),
    ),
    http.get("/api/v1/projects/{project}/runs", ({ response }) => response(200).json([])),
    serveOutput("transcript", []).handler,
    serveOutput("log", []).handler,
    http.untyped.get("/api/v1/artifacts/*", () => new HttpResponse(null, { status: 404 })), // no inputs
    http.post("/api/v1/runs/{run_id}/stop", async ({ request, response }) => {
      posts.push({ path: "stop", body: await request.json() });
      return response(202).json({ run_id: "r1", human_touches: 1, hold_error: "" });
    }),
    http.post("/api/v1/runs/{run_id}/instructions", async ({ request, response }) => {
      const body = await request.json();
      posts.push({ path: "instructions", body });
      steering.push({
        id: `i${String(steering.length + 1)}`,
        text: body.text,
        author: "octo",
        at: "2026-11-01T10:20:00Z",
        state: "queued",
      });
      return response(200).json({ run_id: "r1", human_touches: 1 });
    }),
  );
  return posts;
}

export function Harness() {
  const [step, setStep] = useState<string>();
  return <RunPage runId="r1" project="demo" step={step} onStepChange={setStep} />;
}
