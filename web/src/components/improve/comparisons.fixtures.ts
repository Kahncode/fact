import type { Schemas } from "@/api/client";
import { BENCH, serveImprove, setup } from "@/components/improve/improve.fixtures";
import { http, server } from "@/test/server";

// What the comparison tests serve beside the rest of the tab (`improve.fixtures.ts`): one comparison's page, finished,
// on a task that counts and one left out, and the runs of it.

export const LEFT_OUT = "A run of this task succeeded without reaching the experiment's code.";

const measured = (value: number, change?: number, clear = false) => ({
  value,
  change: change ?? null,
  tasks: 1,
  clear,
});

export function result(
  name: string,
  fields: Partial<Schemas["ArmResult"]> = {},
): Schemas["ArmResult"] {
  return { setup: name, ended: 6, running: 0, succeeded: 6, scores: {}, ...fields };
}

/** The variant costs clearly less, its time says nothing, its score fell by 0.14; as the API gives them, default last. */
export const RESULTS: Schemas["ArmResult"][] = [
  result("tool", {
    succeeded: 5,
    cost_usd: measured(1.38, -0.35, true),
    machine_seconds: measured(1070, 0.03),
    scores: { code_quality: measured(0.66, -0.14, true) },
  }),
  result("default", {
    cost_usd: measured(2.11),
    machine_seconds: measured(1040),
    scores: { code_quality: measured(0.8) },
  }),
];

export const COMPARISON: Schemas["ComparisonOut"] = {
  id: 1,
  experiment: "verify_tool",
  setups: [setup("default"), setup("tool")],
  reference: "default",
  tasks: [BENCH, "fact:demo/bench-2"],
  runs_each: 6,
  state: "finished",
  runs: 12,
  runs_ended: 12,
  started_at: "2026-12-10T10:00:00Z",
  started_by: "Ada",
  ended_at: "2026-12-10T18:00:00Z",
  ready_tasks: 0,
  more_ready: false,
  ahead: 0,
  declared: true,
  cost_usd: 20.5,
  too_few_runs: false,
  score_names: ["code_quality"],
  results: RESULTS,
  task_results: [
    {
      key: BENCH,
      title: "Retire the running label",
      copied_from: "gh:example/demo#1",
      deleted: false,
      results: RESULTS,
      runs: [{ id: "r-tool", setup: "tool", status: "finished", outcome: "succeeded" }],
    },
    {
      key: "fact:demo/bench-2",
      title: "Rename the seeded runs",
      deleted: false,
      left_out: LEFT_OUT,
      results: [],
      runs: [],
    },
  ],
};

function run(id: string, fields: Partial<Schemas["ComparedRun"]>): Schemas["ComparedRun"] {
  return {
    id,
    task_key: BENCH,
    setup: "tool",
    status: "finished",
    outcome: "succeeded",
    cost_usd: 1.5,
    machine_seconds: 600,
    created_at: "2026-12-10T11:00:00Z",
    ended_at: "2026-12-10T12:00:00Z",
    config_version: "3f9c2a1aaaaa",
    before: false,
    ...fields,
  };
}

const RUNS = [
  run("r-stopped", { outcome: "stopped", not_counted: "stopped" }),
  run("r-tool", {}),
  run("r-before", { setup: "default", before: true }),
];

/** The default on two pools, with no experiment: what the project compares when it compares its pools. */
export const POOLS_COMPARISON: Schemas["ComparisonOut"] = {
  ...COMPARISON,
  experiment: null,
  setups: [
    { ...setup("default", "studio"), name: "default on studio" },
    { ...setup("default", "cloud"), name: "default on cloud" },
  ],
  reference: "default on studio",
  results: [result("default on cloud"), result("default on studio")],
  task_results: [],
};

/** The tab's reads, for a project with `pools`, and `comparison` at every id. */
export function serveComparison(
  comparison: Schemas["ComparisonOut"] = COMPARISON,
  pools?: readonly string[],
) {
  serveImprove(pools);
  server.use(
    http.get("/api/v1/projects/{project}/comparisons/{comparison_id}", ({ response }) =>
      response(200).json(comparison),
    ),
    http.get("/api/v1/projects/{project}/comparisons/{comparison_id}/runs", ({ response }) =>
      response(200).json(RUNS, { headers: { "X-Total-Count": String(RUNS.length) } }),
    ),
  );
}

/** The preview the API would give: 2 runs a setup and task are done, each run left costs a dollar. */
export function servePreview(): URLSearchParams[] {
  const asked: URLSearchParams[] = [];
  server.use(
    http.get("/api/v1/projects/{project}/comparison-preview", ({ request, response }) => {
      const query = new URL(request.url).searchParams;
      asked.push(query);
      const each = Number(query.get("runs_each") ?? 3);
      const arms = query.getAll("setups").length * query.getAll("tasks").length;
      const left = arms * Math.max(0, each - 2);
      return response(200).json({
        runs_each: each,
        runs: arms * each,
        runs_ended: arms * each - left,
        runs_going: 0,
        runs_left: left,
        estimated_cost_usd: left,
      });
    }),
  );
  return asked;
}
