import { screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { RecentRuns } from "@/components/recent-runs";
import { renderWithQuery } from "@/test/render";
import { http, server } from "@/test/server";

function runRow(fields: Partial<Schemas["RunRow"]>): Schemas["RunRow"] {
  return {
    id: "01JD7Q2X",
    workflow_id: "task-fact-1",
    project_id: 1,
    task_key: "task:1",
    workflow_type: "task",
    status: "running",
    outcome: null,
    complexity: null,
    trigger: "manual",
    started_by: "cli",
    worker_version: null,
    home_sha: null,
    fact_version: null,
    config_version: null,
    created_at: "2026-11-01T10:00:00Z",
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
    ...fields,
  };
}

test("lists the newest runs, the outcome once a run ended", async () => {
  server.use(
    http.get("/api/v1/runs", ({ query, response }) =>
      response(200).json(
        query.get("limit") === "5"
          ? [
              runRow({ id: "a", task_key: "gh:Kahncode/fact#30", status: "running" }),
              runRow({
                id: "b",
                task_key: "gh:Kahncode/fact#29",
                status: "finished",
                outcome: "failed",
              }),
            ]
          : [],
      ),
    ),
  );

  renderWithQuery(<RecentRuns />);

  const items = within(await screen.findByRole("list", { name: "Recent runs" })).getAllByRole(
    "listitem",
  );
  expect(items.map((item) => item.textContent)).toEqual([
    "gh:Kahncode/fact#30running",
    "gh:Kahncode/fact#29failed",
  ]);
});

test("shows an error when the API refuses", async () => {
  server.use(
    http.get("/api/v1/runs", ({ response }) =>
      response.untyped(new Response(null, { status: 500 })),
    ),
  );

  renderWithQuery(<RecentRuns />);

  expect(await screen.findByRole("alert")).toHaveTextContent("Could not load the runs.");
});
