import type { Schemas } from "@/api/client";
import { AGENTS, NO_TELEMETRY } from "@/test/fixtures";
import { http, server } from "@/test/server";

// The pools read and its writes, as Settings' Runners section and Connect a runner tests serve them.

type Pool = Schemas["RunnerPoolOut"];
type Runner = Schemas["RunnerOut"];

export const SHA = "3e1f9c2";
export const TOKEN = "fact_pool_" + "6Qmk2Zt";

export const KRYOPC: Runner = {
  token_id: 1,
  name: "Samuel's PC",
  machine_id: "kryopc",
  connected: true,
  type: "docker",
  slots: 2,
  free: 0,
  shared: false,
  last_seen: new Date().toISOString(),
  version: "0.15.0",
  hold: null,
  harness_sign_ins: { "claude-code": "subscription" },
  runs: [{ id: "8f2c41d0aaaa", task_key: "gh:acme/home#3", title: "Retry a failed push once" }],
};

export const STUDIO: Runner = {
  ...KRYOPC,
  token_id: 2,
  name: "Studio",
  machine_id: "studio-mac",
  type: "local",
  free: 1,
  shared: false,
  harness_sign_ins: { "claude-code": "api key", codex: "missing" },
  runs: [],
};

const WAITING: Schemas["PoolTokenOut"] = {
  id: 4,
  pool: "acme/default",
  name: "Runner 4",
  created_at: "2026-12-09T10:00:00Z",
  last_used_at: null,
  machine_id: null,
};

export function pool(over: Partial<Pool> = {}): Pool {
  return {
    name: "acme/default",
    pool_type: "docker",
    priority: 0,
    tokens: [],
    max_concurrent_runs: 4,
    hold: "",
    slots_held: 2,
    connections: [KRYOPC, STUDIO],
    waiting: [WAITING],
    ...over,
  };
}

export const PROJECT = {
  name: "acme",
  home_repo: "acme/home",
  repositories: [{ full_name: "acme/home", role: "app", default_branch: "trunk", merge_order: 0 }],
  settings_lines: {},
} as unknown as Schemas["ProjectDetail"];

export interface State {
  pools: Pool[];
  calls: string[];
  /** The factory is one run by `fact dev`. */
  local?: boolean;
}

export function serve(state: State) {
  server.use(
    http.get("/api/v1/pools/{project}", ({ response }) => response(200).json(state.pools)),
    http.get("/api/v1/projects/{project}/workflows", ({ response }) =>
      response(200).json({ workflows: [] }),
    ),
    http.get("/api/v1/version", ({ response }) =>
      response(200).json({
        fact_version: "0.15.0",
        factory_sha: SHA,
        local_factory: state.local ?? false,
        open: [],
        telemetry: NO_TELEMETRY,
        agents: AGENTS,
      }),
    ),
    http.delete("/api/v1/pools/{project}/{pool}/tokens/{token_id}", ({ params, response }) => {
      state.calls.push(`revoke ${params.token_id}`);
      return response(204).empty();
    }),
    http.post("/api/v1/pools/{project}/{pool}/tokens", async ({ request, response }) => {
      const { name } = await request.json();
      state.calls.push(`token ${name}`);
      const record = { ...WAITING, id: 9, name };
      return response(201).json({ record, token: TOKEN });
    }),
    http.patch(
      "/api/v1/pools/{project}/{pool}/tokens/{token_id}",
      async ({ params, request, response }) => {
        const { name } = await request.json();
        state.calls.push(`rename ${params.token_id} ${name}`);
        return response(200).json({ ...WAITING, id: Number(params.token_id), name });
      },
    ),
    http.put("/api/v1/pools/{project}/{pool}/pause", async ({ request, response }) => {
      const body = await request.json();
      state.calls.push(`pause ${JSON.stringify(body)}`);
      const pause = {
        pool: "acme/default",
        reason: body.reason,
        set_by: "person samuel",
        set_at: "2026-12-09T14:02:00Z",
        paused_until: null,
      };
      state.pools = [pool({ pause })];
      return response(200).json({ pause, changed: true });
    }),
    http.delete("/api/v1/pools/{project}/{pool}/pause", ({ response }) => {
      state.calls.push("resume");
      state.pools = [pool()];
      return response(204).empty();
    }),
  );
}
