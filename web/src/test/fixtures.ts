import type { Schemas } from "@/api/client";

// API rows for component tests: every required field, overridden where a test cares.

export function notification(
  fields: Partial<Schemas["NotificationOut"]>,
): Schemas["NotificationOut"] {
  return {
    id: 1,
    run_id: "r1",
    project_id: 1,
    notification_type: "gate_waiting",
    severity: "warning",
    title: "gh:Kahncode/fact#30 needs your answer",
    body: "Approve to go on.",
    link: null,
    created_at: "2026-11-29T09:00:00Z",
    read_at: null,
    resolved_at: null,
    dedupe_key: "r1:gate:needs_human-1",
    informs: false,
    gate_id: "needs_human-1",
    task_key: "gh:Kahncode/fact#30",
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
    can_benchmark: false,
    ...fields,
  };
}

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
    changes_ref: null,
    inputs: null,
    outputs: null,
    ...fields,
  };
}

export function runRow(fields: Partial<Schemas["RunRow"]>): Schemas["RunRow"] {
  return {
    id: "r1",
    workflow_id: "run-task-1-1",
    project_id: 1,
    task_key: "gh:Kahncode/fact#1",
    task_title: "Runs list page",
    workflow_type: "standard",
    status: "running",
    outcome: null,
    complexity: null,
    trigger: "manual",
    started_by: "person",
    worker_version: null,
    home_sha: null,
    fact_version: null,
    config_version: null,
    created_at: "2026-11-01T10:00:00Z",
    started_at: "2026-11-01T10:00:00Z",
    ended_at: null,
    machine_seconds: 0,
    human_wait_seconds: 0,
    tokens_in: 0,
    tokens_out: 0,
    cache_read_tokens: 0,
    cache_write_tokens: 0,
    cost_usd: "0.5",
    cost_unknown_steps: 0,
    human_touches: 0,
    outputs: [],
    prs: [],
    current_stage: { id: "implement", label: "Implement", status: "running" },
    needs_you: false,
    ...fields,
  };
}

/** A task as the Tasks list has it: ready, first in the queue. */
export function task(fields: Partial<Schemas["TaskOut"]>): Schemas["TaskOut"] {
  return {
    key: "gh:acme/app#1",
    id: "1",
    title: "Ready task",
    state: "ready",
    blocked_by: [],
    labels: ["fact:ready"],
    type: "feature",
    complexity: "standard",
    priority: "medium",
    depends_on: [],
    parent: null,
    sub_issues: [],
    url: "https://github.com/acme/app/issues/1",
    last_run: null,
    queue: "next",
    position: 1,
    hold: null,
    hold_detail: "",
    task_hold_detail: "",
    failed_runs: 0,
    waits_on_hidden: false,
    ...fields,
  };
}

// `GET /version`'s telemetry of a factory with no Sentry and no PostHog
export const NO_TELEMETRY: Schemas["TelemetryOut"] = {
  sentry_dsn: null,
  sentry_environment: null,
  posthog_api_key: null,
  posthog_host: null,
};

/** `GET /version`'s docs for agents and check command, for a test that does not look at them. */
export const AGENTS: Schemas["AgentsOut"] = {
  docs_url: "https://app.sofact.dev/docs/agents/0.0.0/",
  check_command: "fact-check .fact",
};

/** A page of a task list holding `tasks`; every one of the filter's unless `total` says there are more. */
export function taskPage(
  tasks: Schemas["TaskOut"][],
  total: number = tasks.length,
): Schemas["TaskPage"] {
  return { tasks, total, open: total, closed: 0 };
}

type Problem = Schemas["ProjectProblem"];

/** A project's problem as the API lists it: what a test does not set is empty, its line's headline the title. */
export function projectProblem(
  problem: Pick<Problem, "case" | "severity" | "title"> & Partial<Problem>,
): Problem {
  return { headline: problem.title, detail: "", reason: "", error: "", checks: [], ...problem };
}
