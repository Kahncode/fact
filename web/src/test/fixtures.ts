import type { Schemas } from "@/api/client";

// API rows for component tests: every required field, overridden where a test cares.

export function notification(
  fields: Partial<Schemas["NotificationOut"]>,
): Schemas["NotificationOut"] {
  return {
    id: 1,
    run_id: "r1",
    project_id: 1,
    kind: "gate_waiting",
    severity: "warning",
    title: "gh:Kahncode/fact#30 waits for you at gate approve_plan-1 (approve_plan)",
    body: "Approve the plan.",
    link: null,
    created_at: "2026-11-29T09:00:00Z",
    read_at: null,
    resolved_at: null,
    dedupe_key: "r1:gate:approve_plan-1",
    ...fields,
  };
}

export function runDetail(fields: Partial<Schemas["RunDetail"]>): Schemas["RunDetail"] {
  return {
    id: "r1",
    workflow_id: "run-1",
    project_id: 1,
    task_key: "gh:Kahncode/fact#30",
    temporal_url: "",
    workflow_type: "standard",
    status: "waiting",
    outcome: null,
    complexity: null,
    trigger: "manual",
    started_by: "person",
    worker_version: null,
    home_sha: null,
    fact_version: null,
    config_version: null,
    created_at: "2026-11-29T08:00:00Z",
    started_at: null,
    ended_at: null,
    machine_seconds: 0,
    human_wait_seconds: 0,
    tokens_in: 0,
    tokens_out: 0,
    cache_read_tokens: 0,
    cache_write_tokens: 0,
    cost_usd: "0",
    cost_unknown_steps: 0,
    human_touches: 0,
    steps: [],
    outputs: [],
    manifest: null,
    ...fields,
  };
}

export function step(fields: Partial<Schemas["StepOut"]>): Schemas["StepOut"] {
  return {
    id: "s1",
    run_id: "r1",
    stage_id: "implement",
    name: null,
    kind: "agent",
    attempt: 1,
    status: "finished",
    outcome: "passed",
    harness: null,
    model: null,
    queued_at: null,
    started_at: "2026-11-01T10:00:00Z",
    ended_at: "2026-11-01T10:10:00Z",
    wait_seconds: 0,
    tokens_in: 0,
    tokens_out: 0,
    cache_read_tokens: 0,
    cache_write_tokens: 0,
    cost_usd: null,
    usage_partial: false,
    turns: null,
    peak_context_tokens: null,
    log_ref: null,
    transcript_ref: null,
    outputs: null,
    ...fields,
  };
}
