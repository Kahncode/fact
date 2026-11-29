import { fireEvent, screen, within } from "@testing-library/react";
import { sse } from "msw";
import { useState } from "react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { RunsList } from "@/components/runs/runs-list";
import { useLiveUpdates } from "@/lib/live-updates";
import type { RunsSearch } from "@/lib/runs-search";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

function runRow(fields: Partial<Schemas["RunRow"]>): Schemas["RunRow"] {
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
    ...fields,
  };
}

// The page as a route shows it: the search (the URL) held by the caller, which the filters replace.
function Harness() {
  const [search, setSearch] = useState<RunsSearch>({ page: 2 });
  return (
    <>
      <output data-testid="search">{JSON.stringify(search)}</output>
      <RunsList project="demo" search={search} onSearchChange={setSearch} />
    </>
  );
}

function LiveHarness() {
  useLiveUpdates();
  return <Harness />;
}

test("a filter goes into the search and the query, back on the first page", async () => {
  const queries: URLSearchParams[] = [];
  server.use(
    http.get("/api/v1/runs", ({ request, response }) => {
      const query = new URL(request.url).searchParams;
      queries.push(query);
      const failed = query.get("outcome") === "failed";
      return response(200).json([
        runRow(
          failed
            ? { id: "f", status: "finished", outcome: "failed", task_key: "task:failed" }
            : { id: "r", task_key: "task:running" },
        ),
      ]);
    }),
  );

  renderWithRouter(<Harness />);
  await screen.findByText("task:running");
  expect(queries[0]?.get("offset")).toBe("50");

  fireEvent.change(screen.getByLabelText("Outcome"), { target: { value: "failed" } });

  expect(await screen.findByText("task:failed")).toBeInTheDocument();
  expect(screen.getByTestId("search")).toHaveTextContent('{"outcome":"failed"}');
  const last = queries.at(-1);
  expect([last?.get("project"), last?.get("outcome"), last?.get("offset")]).toEqual([
    "demo",
    "failed",
    "0",
  ]);
  expect(screen.queryByText("task:running")).not.toBeInTheDocument();
});

test("a run change on the stream refreshes its row", async () => {
  let finished = false;
  let send: () => void = () => undefined;
  const connected = new Promise<void>((resolve) => {
    server.use(
      http.get("/api/v1/runs", ({ response }) =>
        response(200).json([
          runRow(
            finished
              ? {
                  status: "finished",
                  outcome: "succeeded",
                  ended_at: "2026-11-01T10:05:00Z",
                  current_stage: null,
                  prs: [
                    {
                      repo: "Kahncode/fact",
                      number: 7,
                      url: "https://github.com/Kahncode/fact/pull/7",
                      state: "merged",
                      label: "fact:auto-merge",
                    },
                  ],
                }
              : {},
          ),
        ]),
      ),
      sse(`${window.location.origin}/api/v1/stream`, ({ client }) => {
        send = () => {
          client.send({ data: JSON.stringify({ type: "run", id: "r1", project: "demo" }) });
        };
        resolve();
      }),
    );
  });

  renderWithRouter(<LiveHarness />);
  const table = await screen.findByRole("table", { name: "Runs" });
  expect(within(table).getByText("Implement")).toBeInTheDocument();

  await connected;
  finished = true;
  send();

  expect(await within(table).findByText("Succeeded")).toBeInTheDocument();
  const row = within(table).getByRole("row", { name: /Succeeded/ });
  expect(row).toHaveTextContent("5m 00s");
  expect(within(row).getByRole("link", { name: /fact#7/ })).toHaveTextContent(
    "fact#7merged· auto merge",
  );
});
