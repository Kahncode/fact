import { fireEvent, screen, within } from "@testing-library/react";
import { sse } from "msw";
import { useState } from "react";
import { beforeEach, expect, test } from "vitest";

import { RunsList } from "@/components/runs/runs-list";
import { useLiveUpdates } from "@/lib/live-updates";
import type { RunsSearch } from "@/lib/runs-search";
import { runRow } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

function workflow(name: string) {
  return {
    name,
    path: `.fact/workflows/${name}.yaml`,
    types: [],
    complexities: [],
    stages: [],
    change_sets: [],
  };
}

beforeEach(() => {
  server.use(
    http.get("/api/v1/projects/{name}/workflows", ({ response }) =>
      response(200).json({ workflows: ["deploy", "plan", "standard"].map(workflow) }),
    ),
  );
});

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
  useLiveUpdates(["home"]);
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

test("checking several workflows queries each and merges them in the API's order", async () => {
  const asked: (string | null)[] = [];
  server.use(
    http.get("/api/v1/runs", ({ request, response }) => {
      const type = new URL(request.url).searchParams.get("workflow_type");
      asked.push(type);
      const rows = {
        plan: [runRow({ id: "p", task_key: "task:plan", created_at: "2026-11-01T09:00:00Z" })],
        standard: [
          runRow({ id: "s", task_key: "task:standard", created_at: "2026-11-01T11:00:00Z" }),
        ],
      }[type ?? ""];
      return response(200).json(rows ?? [runRow({ id: "a", task_key: "task:any" })]);
    }),
  );

  renderWithRouter(<Harness />);
  await screen.findByText("task:any");
  const filters = screen.getByRole("search", { name: "Filter runs" });
  fireEvent.click(within(filters).getByRole("button", { name: "Workflow" }));
  fireEvent.click(within(filters).getByRole("checkbox", { name: "standard" }));
  fireEvent.click(within(filters).getByRole("checkbox", { name: "plan" }));

  expect(await screen.findByText("task:plan")).toBeInTheDocument();
  expect(screen.getByTestId("search")).toHaveTextContent('{"workflow":["plan","standard"]}');
  expect(asked).toEqual(expect.arrayContaining(["plan", "standard"]));
  const table = screen.getByRole("table", { name: "Runs" });
  const keys = within(table)
    .getAllByRole("link", { name: /^task:/ })
    .map((link) => link.textContent);
  expect(keys).toEqual(["task:standard", "task:plan"]);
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
  expect(
    within(row).getByRole("link", { name: "Pull request Kahncode/fact#7 · merged · auto merge" }),
  ).toHaveTextContent("#7");
});
