import { HttpResponse } from "msw";

import type { Schemas } from "@/api/client";
import { task, taskPage } from "@/test/fixtures";
import { http, server } from "@/test/server";

const SETTINGS = {
  task_source: { type: "github", repo: "acme/home" },
  repositories: [{ full_name: "acme/home", role: "backend", default_branch: "trunk" }],
};

type Spend = NonNullable<Schemas["ProjectDetail"]["spend"]>;

export interface State {
  name?: string;
  paused: boolean;
  openRuns?: number;
  visibility?: Schemas["ProjectDetail"]["visibility"];
  /** The repositories the API finds not public when asked to make the project public. */
  privateRepos?: string[];
  /** The project's current AI edit. */
  edit?: Schemas["CurrentEdit"];
  /** What the project spent today of its daily budget; without it the API gives none. */
  spend?: Pick<Spend, "budget_usd" | "spent_usd" | "held">;
  calls: string[];
}

function project(
  paused: boolean,
  openRuns = 0,
  name = "acme",
  visibility: Schemas["ProjectDetail"]["visibility"] = "private",
): Schemas["ProjectDetail"] {
  return {
    id: 1,
    name,
    home_repo: "acme/home",
    status: "active",
    path: null,
    repositories: [
      { full_name: "acme/home", role: "backend", default_branch: "trunk", merge_order: 0 },
    ],
    paused,
    visibility,
    access: "write",
    open_runs: openRuns,
    quiet: false,
    first_sync_requested: false,
    starved: false,
    held: [],
    settings: SETTINGS,
    settings_error: null,
    pools: [
      {
        pool: "acme/docker",
        project: "acme",
        pool_type: "docker",
        priority: 0,
        max_concurrent_runs: 3,
        slots: 1,
        active: 2,
        hold: "",
      },
    ],
  };
}

const WORKFLOWS: Schemas["ProjectWorkflows"] = {
  error: null,
  workflows: [
    {
      name: "standard",
      path: ".fact/workflows/standard.yaml",
      change_sets: [
        {
          step: "ship",
          merge_method: "rebase",
          auto_merge: false,
        },
      ],
    },
    {
      name: "plan",
      path: ".fact/workflows/plan.yaml",
      base: { name: "stock", repo: "acme/fact", ref: "c79323c" },
      change_sets: [],
    },
  ],
};

const INSIGHTS: Schemas["ProjectInsights"] = {
  from: "1970-01-01T00:00:00Z",
  to: "2026-12-01T12:00:00Z",
  project: "acme",
  runs: 12,
  days: [],
  merged_days: [],
  cost_days: [],
  action_days: [],
  tasks_done: 4,
  cost_usd: "42.50",
  cost_unknown_steps: 0,
  cost_per_task_usd: null,
  needed_person_share: null,
  auto_merged_share: null,
  stages: [],
  tokens: { uncached_input: 0, cache_read: 0, cache_write: 0, output: 0 },
  models: [],
};

export function serve(state: State) {
  const current = (): Schemas["ProjectDetail"] => ({
    ...project(state.paused, state.openRuns, state.name, state.visibility),
    spend: state.spend
      ? {
          ...state.spend,
          unknown_steps: 0,
          lifted: false,
          day: "2026-12-01",
          resets_at: "2026-12-02T00:00:00Z",
        }
      : null,
  });
  server.use(
    http.get("/api/v1/projects/{project}", ({ response }) => response(200).json(current())),
    http.get("/api/v1/projects/{project}/workflows", ({ response }) =>
      response(200).json(WORKFLOWS),
    ),
    http.post("/api/v1/projects/{project}/pause", ({ response }) => {
      state.calls.push("pause");
      state.paused = true;
      return response(200).json(current());
    }),
    http.post("/api/v1/projects/{project}/resume", ({ response }) => {
      state.calls.push("resume");
      state.paused = false;
      return response(200).json(current());
    }),
    http.put("/api/v1/projects/{project}/visibility", async ({ request, response }) => {
      const { visibility } = await request.json();
      state.calls.push(visibility);
      if (visibility === "public" && state.privateRepos?.length) {
        const detail = `acme cannot be public: not public on GitHub or not readable by the App: ${state.privateRepos.join(", ")}`;
        // the schema declares no 409: the route raises it as an HTTPException
        return response.untyped(HttpResponse.json({ detail }, { status: 409 }));
      }
      state.visibility = visibility;
      return response(200).json(current());
    }),
    http.get("/api/v1/projects/{project}/edit", ({ response }) =>
      response(200).json(state.edit ?? { state: "none" }),
    ),
    http.post("/api/v1/projects/{project}/edit", async ({ request, response }) => {
      const { message } = await request.json();
      state.calls.push(`edit "${message}"`);
      const run = {
        run_id: "r-edit",
        workflow_id: "w",
        workflow_type: "edit",
        project: "acme",
      };
      return response(201).json({ key: "fact:acme/edit-1", run, resumed: false });
    }),
    http.get("/api/v1/projects/{project}/insights", ({ response }) => response(200).json(INSIGHTS)),
    http.get("/api/v1/projects/{project}/repository-setup", ({ response }) =>
      response(200).json({ repositories: [] }),
    ),
    http.get("/api/v1/pools/{project}", ({ response }) =>
      response(200).json([
        {
          name: "acme/docker",
          pool_type: "docker",
          tokens: [],
          max_concurrent_runs: 3,
          hold: "",
          slots_held: 0,
          connections: [],
          waiting: [],
        },
      ]),
    ),
    http.get("/api/v1/projects/{project}/repository-confirmations", ({ response }) =>
      response(200).json({ waiting: [] }),
    ),
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(
        taskPage([task({ key: "gh:acme/home#1" }), task({ key: "gh:acme/home#2" })]),
      ),
    ),
    http.delete("/api/v1/projects/{project}", async ({ request, response }) => {
      const body = await request.json();
      state.calls.push(`delete ${body.name}`);
      return response(204).empty();
    }),
  );
}

export const NO_DELETE = () => {
  throw new Error("not deleted");
};
