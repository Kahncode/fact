import type { Schemas } from "@/api/client";

// A workflow's dashboard's seeded numbers: two versions in the window, v2 adding Checks and removing Review.

const spread = (median: number) => ({ median, p25: median / 2, p75: median * 2 });
const DAYS = ["2026-11-27", "2026-11-28", "2026-11-29"];

export function stage(fields: Partial<Schemas["StageInsight"]>): Schemas["StageInsight"] {
  return {
    stage_id: "implement",
    label: "Implement",
    runs: 4,
    attempts: 6,
    retries: 2,
    cost_usd: "3.50",
    cost_unknown_steps: 0,
    cost_per_run_usd: "0.875",
    machine_seconds: 1800,
    machine_seconds_per_run: 450,
    previous_machine_seconds_per_run: 600,
    previous_cost_per_run_usd: "0.70",
    failed_runs: 1,
    first_version: 1,
    tokens: { uncached_input: 1200, cache_read: 50000, cache_write: 8000, output: 3000 },
    attempt_runs: { once: 3, twice: 0, three_times: 1, four_or_more: 0 },
    days: DAYS.map((day, index) => ({
      day,
      runs: index === 1 ? 0 : 2,
      seconds: index === 1 ? null : spread(400),
      cost_usd: index === 1 ? null : spread(0.5),
      cost_unknown_runs: index === 2 ? 1 : 0,
    })),
    ...fields,
  };
}

const STAGES = [
  stage({}),
  stage({
    stage_id: "checks",
    label: "Checks",
    runs: 3,
    attempts: 5,
    cost_usd: "0",
    cost_per_run_usd: "0",
    machine_seconds: 300,
    machine_seconds_per_run: 100,
    previous_machine_seconds_per_run: null,
    previous_cost_per_run_usd: null,
    failed_runs: 2,
    first_version: 2,
  }),
  stage({ stage_id: "review", label: "Review", runs: 1, attempts: 1, failed_runs: 0 }),
];

const VERSIONS: Schemas["VersionInsight"][] = [
  {
    number: 2,
    current: true,
    first_run_at: "2026-11-28T09:00:00Z",
    last_run_at: "2026-11-29T09:00:00Z",
    added: [{ id: "checks", label: "Checks" }],
    removed: [{ id: "review", label: "Review" }],
    runs: 4,
    success_rate: 0.75,
    median_machine_seconds: 900,
    attempts_per_stage: 1.5,
  },
  {
    number: 1,
    current: false,
    first_run_at: "2026-10-01T09:00:00Z",
    last_run_at: "2026-11-27T09:00:00Z",
    added: [],
    removed: [],
    runs: 1,
    success_rate: null,
    median_machine_seconds: null,
    attempts_per_stage: 1,
  },
];

export const WORKFLOW: Schemas["WorkflowInsights"] = {
  first_day: "2026-11-27",
  last_day: "2026-11-29",
  no_full_day_yet: false,
  project: "acme",
  workflow_type: "standard",
  runs: 5,
  edges: [],
  moves: [],
  days: DAYS.map((day) => ({
    day,
    auto_merged: 1,
    human_review: 0,
    failed: 0,
    other: 1,
  })),
  merged_days: DAYS.map((day) => ({ day, no_person: 1, needed_person: 0 })),
  stages: STAGES,
  tokens: { uncached_input: 1200, cache_read: 50000, cache_write: 8000, output: 3000 },
  models: [],
  headline: {
    runs: 5,
    success_rate: 0.8,
    median_total_seconds: 3600,
    median_machine_seconds: 900,
    cost_per_run_usd: "2.48",
    cost_unknown_runs: 1,
    attempts_per_stage: 1.5,
    previous: {
      runs: 4,
      success_rate: 0.5,
      median_total_seconds: 4800,
      median_machine_seconds: 900,
      cost_per_run_usd: "2.00",
      cost_unknown_runs: 0,
      attempts_per_stage: 1,
    },
  },
  time_days: DAYS.map((day, index) => ({
    day,
    runs: index === 1 ? 0 : 2,
    total_seconds: index === 1 ? null : spread(3600),
    machine_seconds: index === 1 ? null : spread(900),
    waiting_seconds: index === 1 ? null : spread(1200),
    cost_usd: index === 1 ? null : spread(2.5),
    cost_unknown_runs: index === 2 ? 1 : 0, // Nov 29: one of its two runs reported no cost
    cost_runs: [2, 0, 1][index] ?? 0,
  })),
  versions: VERSIONS,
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
      description: "Runs the tests on the change.",
    },
  ],
};

export const WORKFLOWS: Schemas["ProjectWorkflows"] = {
  error: null,
  workflows: [
    {
      name: "standard",
      path: ".fact/workflows/standard.yaml",
      change_sets: [],
    },
  ],
};
