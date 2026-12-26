import type { Schemas } from "@/api/client";
import { http, server } from "@/test/server";

// What the Improve tab's component tests serve: two benchmark tasks (one copied, one written by hand) whose first has
// three points over two config versions, an active experiment with a report and an ended one,
// and two scorers.

export const PROJECT = "demo";
export const BENCH = "fact:demo/bench-1";

type Point = Schemas["PointOut"];

const spread = (median: number, low = median, high = median) => ({ median, low, high, count: 3 });

export function benchRun(
  id: string,
  day: number,
  fields: Partial<Schemas["PointRun"]> = {},
): Schemas["PointRun"] {
  return {
    id,
    status: "finished",
    outcome: "succeeded",
    cost_usd: 3,
    machine_seconds: 600,
    created_at: `2026-12-0${String(day)}T10:00:00Z`,
    ...fields,
  };
}

export function point(id: number, fields: Partial<Point>): Point {
  return {
    id,
    task_key: BENCH,
    config_version: "3f9c2a1aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    fact_version: "0.5.2",
    repetitions: 3,
    full: true,
    created_at: `2026-12-0${String(id)}T10:00:00Z`,
    runs: 3,
    running: 0,
    succeeded: 3,
    run_list: ["a", "b", "c"].map((letter) => benchRun(`r${String(id)}${letter}`, id)),
    cost_usd: spread(3, 2.5, 3.5),
    machine_seconds: spread(600, 500, 700),
    scores: { code_quality: spread(0.8), ci_fixes: spread(1) },
    score_names: ["code_quality", "ci_fixes"],
    runtime_versions: [{ harness: "claude-code", harness_version: "2.4.0", served_model: "opus" }],
    ...fields,
  };
}

export const POINTS: Point[] = [
  point(1, {
    config_version: "7d1b9e4aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
    cost_usd: spread(4, 3.5, 4.5),
  }),
  point(2, { cost_usd: spread(3.2) }),
  point(3, { cost_usd: spread(2.88), machine_seconds: spread(720), succeeded: 2 }),
];

export const TASK: Schemas["BenchmarkTaskOut"] = {
  key: BENCH,
  title: "Retire the running label",
  body: "Drop `fact:running` everywhere.",
  work_type: "chore",
  complexity: "standard",
  labels: [],
  base_sha: { "example/demo": "a41e0c7aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa" },
  copied_from: "gh:example/demo#1",
  created_at: "2026-12-01T09:00:00Z",
  progress: { state: "up_to_date", runs_ended: 3, repetitions: 3 },
};

export const TASKS: Schemas["BenchmarkTaskRow"][] = [
  {
    key: TASK.key,
    title: TASK.title,
    work_type: "chore",
    complexity: "standard",
    copied_from: "gh:example/demo#1",
    created_at: TASK.created_at,
    progress: { state: "up_to_date", runs_ended: 3, repetitions: 3 },
    recent: POINTS,
  },
  {
    key: "fact:demo/bench-2",
    title: "Rename the seeded runs",
    work_type: "feature",
    complexity: "standard",
    copied_from: null,
    created_at: "2026-12-02T09:00:00Z",
    progress: { state: "never_run", runs_ended: 0, repetitions: null },
    recent: [],
  },
];

const estimate = (median: number, n = 6) => ({
  n,
  median,
  low: median * 0.95,
  high: median * 1.05,
});

function arm(variant: string, runs: number, cost: number, score: number): Schemas["ArmSummary"] {
  return {
    variant,
    runs,
    outcomes: { succeeded: runs - 1, failed: 1 },
    measures: { cost_usd: estimate(cost), machine_seconds: estimate(800), turns: estimate(60) },
    scores: { code_quality: estimate(score) },
    by_work_type: { feature: { cost_usd: estimate(cost) } },
    by_complexity: { standard: { cost_usd: estimate(cost) } },
  };
}

export const REPORT: Schemas["ReportOut"] = {
  run_id: "analysis1234",
  recorded_at: "2026-12-10T10:00:00Z",
  recommendation: "continue",
  confidence: "directional",
  summary: "The tool arm is cheaper at the same outcome.",
  report: "## What changed\n\nChecks fixes fall from 1.4 to 0.6 per run.",
};

export const EXPERIMENT: Schemas["ExperimentDetail"] = {
  name: "verify_tool",
  declared: true,
  description: "Give implement a verify tool.",
  variants: { tool: 0.5 },
  scorers: ["code_quality"],
  analyze: null,
  arms: [arm("default", 10, 3, 0.8), arm("tool", 8, 2.4, 0.92)],
  latest_report: REPORT,
  runs: [],
  forced_runs: [],
  reports: [REPORT],
};

export const EXPERIMENTS: Schemas["ExperimentOut"][] = [
  EXPERIMENT,
  {
    name: "session_labels",
    declared: false,
    description: "Label sessions.",
    variants: {},
    scorers: [],
    arms: [],
  },
];

export const SCORERS: Schemas["ScorerOut"][] = [
  {
    name: "code_quality",
    version: "cfg12345678",
    sample: 0,
    batch: 10,
    task_key: "fact:demo/scorer-code_quality",
    scores: ["code_quality"],
    runs_as: ["agent"],
    used_by: ["verify_tool", "benchmarks"],
    runs_scored: 14,
    cost_usd: "1.25",
    held: false,
  },
  {
    name: "diff_shape",
    version: "cfg12345678",
    sample: 1,
    batch: 10,
    task_key: "fact:demo/scorer-diff_shape",
    scores: ["diff_lines", "files"],
    runs_as: ["shell"],
    used_by: [],
    runs_scored: 40,
    cost_usd: "0",
    held: false,
  },
];

const comparison = {
  experiment: "verify_tool",
  variants: ["tool"],
  tasks: [BENCH],
  runs_each: 3,
  started_at: "2026-12-10T10:00:00Z",
  started_by: "Ada",
};

export const RUNNING: Schemas["ComparisonRow"] = {
  ...comparison,
  id: 2,
  state: "running",
  runs: 6,
  runs_ended: 1,
};

/** Newest first; the ended one's experiment is no longer declared. */
export const COMPARISONS: Schemas["ComparisonRow"][] = [
  RUNNING,
  { ...comparison, id: 1, experiment: "short_plan", state: "finished", runs: 6, runs_ended: 6 },
];

/** The project and every Improve read, as seeded. */
export function serveImprove() {
  server.use(
    http.get("/api/v1/projects/{project}", ({ response }) =>
      response(200).json({
        id: 1,
        name: PROJECT,
        home_repo: "example/demo",
        repositories: [
          { full_name: "example/demo", role: "app", default_branch: "main", merge_order: 0 },
        ],
        status: "active",
        paused: false,
        visibility: "public",
        access: "admin",
        open_runs: 0,
        quiet: false,
        first_sync_requested: false,
        starved: false,
      }),
    ),
    http.get("/api/v1/projects/{project}/improve-counts", ({ response }) =>
      response(200).json({
        benchmarks: TASKS.length,
        comparisons: COMPARISONS.length,
        experiments: EXPERIMENTS.length,
        scorers: SCORERS.length,
      }),
    ),
    http.get("/api/v1/projects/{project}/benchmarks", ({ response }) => response(200).json(TASKS)),
    http.get("/api/v1/projects/{project}/benchmarks/fill", ({ response }) =>
      response(200).json(null),
    ),
    http.get("/api/v1/projects/{project}/benchmarks/tasks/{key}", ({ response }) =>
      response(200).json(TASK),
    ),
    http.get("/api/v1/projects/{project}/benchmarks/tasks/{key}/points", ({ params, response }) =>
      response(200).json(params.key === BENCH ? POINTS : []),
    ),
    http.get("/api/v1/projects/{project}/comparisons", ({ query, response }) => {
      const asked = query.get("experiment");
      const rows = COMPARISONS.filter((row) => !asked || row.experiment === asked);
      return response(200).json(rows, { headers: { "X-Total-Count": String(rows.length) } });
    }),
    http.get("/api/v1/projects/{project}/experiments", ({ response }) =>
      response(200).json(EXPERIMENTS),
    ),
    http.get("/api/v1/projects/{project}/experiments/{name}", ({ response }) =>
      response(200).json(EXPERIMENT),
    ),
    http.get("/api/v1/projects/{project}/scorers", ({ response }) => response(200).json(SCORERS)),
    http.get("/api/v1/projects/{project}/scorers/{name}", ({ params, response }) => {
      const found = SCORERS.find((scorer) => scorer.name === params.name);
      return found
        ? response(200).json(found)
        : response.untyped(new Response(null, { status: 404 }));
    }),
  );
}

/** A scorer's weeks and two scored runs, whatever the score; returns each score and order its runs were asked in. */
export function serveScorer({
  note = "One helper repeated in two files.",
}: { note?: string | null } = {}) {
  const asked: string[] = [];
  const run = (id: string, title: string, number: number): Schemas["ScoredRun"] => ({
    run_id: id,
    task_key: `gh:example/demo#${String(number)}`,
    task_title: title,
    value: 0.84,
    note: null,
    recorded_at: "2026-12-20T10:00:00Z",
  });
  server.use(
    http.get("/api/v1/projects/{project}/scorers/{name}/weeks", ({ response }) =>
      response(200).json([
        { week: "2026-12-07", spread: spread(0.7, 0.6, 0.9) },
        { week: "2026-12-14", spread: null },
        { week: "2026-12-21", spread: spread(0.81, 0.7, 0.95) },
      ]),
    ),
    http.get("/api/v1/projects/{project}/scorers/{name}/runs", ({ query, response }) => {
      asked.push(`${query.get("score")} ${query.get("order") ?? ""}`);
      const runs = [
        { ...run("run-a", "Retry flaky checks once", 214), note },
        run("run-b", "Tidy the header", 210),
      ];
      return response(200).json({ runs, total: runs.length });
    }),
  );
  return asked;
}
