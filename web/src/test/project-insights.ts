import type { Schemas } from "@/api/client";

// The project overview's seeded numbers, for its tests (`routes/insights.test.tsx`, `routes/insights-links.test.tsx`).

function stage(fields: Partial<Schemas["StageInsight"]>): Schemas["StageInsight"] {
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
    failed_runs: 1,
    tokens: { uncached_input: 1200, cache_read: 50000, cache_write: 8000, output: 3000 },
    attempt_runs: { once: 3, twice: 0, three_times: 1, four_or_more: 0 },
    days: [],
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
    retries: 2,
    cost_usd: "0",
    cost_per_run_usd: "0",
    machine_seconds: 300,
    machine_seconds_per_run: 100,
    failed_runs: 2,
    tokens: { uncached_input: 0, cache_read: 0, cache_write: 0, output: 0 },
  }),
];

const TOKENS = { uncached_input: 1500, cache_read: 900000, cache_write: 120000, output: 45000 };

const MODELS: Schemas["ModelUsage"][] = [
  {
    harness: "claude-code",
    model: "claude-sonnet-5-5",
    steps: 5,
    tokens: { uncached_input: 1000, cache_read: 800000, cache_write: 100000, output: 40000 },
    cost_usd: "10.40",
    cost_unknown_steps: 0,
  },
  {
    harness: "claude-code",
    model: null,
    steps: 2,
    tokens: { uncached_input: 500, cache_read: 100000, cache_write: 20000, output: 5000 },
    cost_usd: "2.00",
    cost_unknown_steps: 2,
  },
];

export const PROJECT: Schemas["ProjectInsights"] = {
  from: "2026-11-27T00:00:00Z",
  to: "2026-11-29T12:00:00Z",
  project: "acme",
  runs: 7,
  days: [
    { day: "2026-11-27", auto_merged: 2, human_review: 0, failed: 1, other: 0 },
    { day: "2026-11-28", auto_merged: 0, human_review: 1, failed: 2, other: 0 },
    { day: "2026-11-29", auto_merged: 0, human_review: 0, failed: 0, other: 1 },
  ],
  merged_days: [
    { day: "2026-11-27", no_person: 2, needed_person: 0 },
    { day: "2026-11-28", no_person: 1, needed_person: 1 },
    { day: "2026-11-29", no_person: 0, needed_person: 0 },
  ],
  cost_days: [
    { day: "2026-11-27", cost_usd: "8.40", cost_unknown_steps: 0, runs: 3 },
    { day: "2026-11-28", cost_usd: "4.00", cost_unknown_steps: 2, runs: 2 },
    { day: "2026-11-29", cost_usd: "0", cost_unknown_steps: 0, runs: 0 },
  ],
  action_days: [
    { day: "2026-11-27", opened: 3, resolved: 1, outstanding: 2 },
    { day: "2026-11-28", opened: 1, resolved: 2, outstanding: 1 },
    { day: "2026-11-29", opened: 2, resolved: 0, outstanding: 3 },
  ],
  tasks_done: 3,
  cost_usd: "12.40",
  cost_unknown_steps: 2,
  cost_per_task_usd: "4.1333",
  needed_person_share: 0.5,
  auto_merged_share: 2 / 3,
  stages: STAGES,
  tokens: TOKENS,
  models: MODELS,
};

export const WORKFLOWS: Schemas["ProjectWorkflows"] = {
  error: null,
  secrets: [],
  workflows: [
    {
      name: "standard",
      path: ".fact/workflows/standard.yaml",
      types: [],
      complexities: [],
      stages: [],
      change_sets: [],
    },
  ],
};
