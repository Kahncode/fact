import type { Schemas } from "@/api/client";

// Held for a human in a paused project, and waiting on #2: the scheduler reports the project's hold first.
export const HELD: Schemas["TaskDetail"] = {
  key: "gh:acme/app#1",
  id: "1",
  title: "Held task",
  state: "needs_human",
  blocked_by: ["gh:acme/app#2"],
  labels: ["fact:ready", "fact:needs-human"],
  type: "feature",
  complexity: "standard",
  priority: "medium",
  depends_on: ["gh:acme/app#2"],
  parent: null,
  sub_issues: [],
  url: "https://github.com/acme/app/issues/1",
  last_run: null,
  queue: "held",
  position: null,
  hold: "paused",
  hold_detail: "project acme is paused",
  failed_runs: 0,
  waits_on_hidden: false,
  task_hold: "needs_human",
  task_hold_detail: "",
  run_now_refusal:
    "gh:acme/app#1 needs you: answer it on its Needs you card (your inbox, or the task's page)",
  body: "",
  acceptance_criteria: [],
  needs: null,
  can_benchmark: false,
  runs: [],
};

// A scheduled task, switched on, waiting for its next fire.
export const SCHEDULED: Schemas["TaskDetail"] = {
  ...HELD,
  key: "fact:acme/nightly",
  id: "nightly",
  url: null,
  state: "planned", // not due until its next fire
  labels: [],
  blocked_by: [],
  depends_on: [],
  queue: "not_ready",
  hold: null,
  task_hold: null,
  run_now_refusal: null,
  schedule: {
    cron: "0 3 * * *",
    next_fire: new Date(Date.now() + 5 * 3_600_000).toISOString(), // in 5 hours, at load
    next_fire_from: "temporal",
    file: ".fact/schedules/nightly.yaml",
    file_url: "https://github.com/acme/app/blob/HEAD/.fact/schedules/nightly.yaml",
  },
};
