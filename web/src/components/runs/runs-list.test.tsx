import { fireEvent, screen, within } from "@testing-library/react";
import { sse } from "msw";
import { useState } from "react";
import { beforeEach, expect, test, vi } from "vitest";

import { RunsList } from "@/components/runs/runs-list";
import { useLiveUpdates } from "@/lib/live-updates";
import { parseRunsSearch, type RunsSearch } from "@/lib/runs-search";
import { runRow } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// the stream's hints refetch at the end of a window: a short one here, their real lengths are `live-updates.refetch.test.tsx`'s
vi.mock("@/lib/refresh-times", async (original) => ({
  ...(await original<object>()),
  WINDOW_MS: { chat: 20, open: 20, count: 20, list: 20, insights: 20 },
}));

function workflow(name: string) {
  return {
    name,
    path: `.fact/workflows/${name}.yaml`,
    stages: [],
    change_sets: [],
  };
}

beforeEach(() => {
  server.use(
    http.get("/api/v1/projects/{project}/workflows", ({ response }) =>
      response(200).json({ workflows: ["deploy", "plan", "standard"].map(workflow) }),
    ),
  );
});

// The page as a route shows it: the search (the URL) held by the caller, which the filters replace.
function Harness({ initial = { page: 2 } }: { initial?: RunsSearch }) {
  const [search, setSearch] = useState<RunsSearch>(initial);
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
    http.get("/api/v1/projects/{project}/runs", ({ request, response }) => {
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
  expect([last?.get("outcome"), last?.get("offset")]).toEqual(["failed", "0"]);
  expect(screen.queryByText("task:running")).not.toBeInTheDocument();
});

test("checking several workflows asks for all of them in one query", async () => {
  const asked: string[][] = [];
  server.use(
    http.get("/api/v1/projects/{project}/runs", ({ request, response }) => {
      const types = new URL(request.url).searchParams.getAll("workflow_type");
      asked.push(types);
      const rows =
        types.length === 2
          ? [
              runRow({ id: "s", task_key: "task:standard" }),
              runRow({ id: "p", task_key: "task:plan" }),
            ]
          : [runRow({ id: "a", task_key: "task:any" })];
      return response(200).json(rows);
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
  expect(asked.at(-1)).toEqual(["plan", "standard"]);
  expect(asked).not.toContainEqual(["plan"]);
});

test("a run change on the stream refreshes its row", async () => {
  let finished = false;
  let send: () => void = () => undefined;
  const connected = new Promise<void>((resolve) => {
    server.use(
      http.get("/api/v1/projects/{project}/runs", ({ response }) =>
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
                      merge_review: "auto_merged",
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

  // the stream coalesces its hints: the refetch comes at the end of the window
  expect(await within(table).findByText("Succeeded")).toBeInTheDocument();
  const row = within(table).getByRole("row", { name: /Succeeded/ });
  expect(row).toHaveTextContent("5m 00s");
  expect(
    within(row).getByRole("link", { name: "Pull request Kahncode/fact#7 · merged · Auto merged" }),
  ).toHaveTextContent("#7");
});

test("`j` and `k` move the focused row and Enter opens its run", async () => {
  server.use(
    http.get("/api/v1/projects/{project}/runs", ({ response }) =>
      response(200).json([runRow({ id: "a" }), runRow({ id: "b" })]),
    ),
  );
  const { router } = renderWithRouter(<Harness />);
  const table = await screen.findByRole("table", { name: "Runs" });
  const links = table.querySelectorAll("[data-row-link]");

  fireEvent.keyDown(document.body, { key: "j" });
  fireEvent.keyDown(document.body, { key: "j" });
  expect(links[1]).toHaveFocus();
  fireEvent.keyDown(document.body, { key: "k" });
  expect(links[0]).toHaveFocus();
  fireEvent.keyDown(links[0] ?? document.body, { key: "Enter" });

  await expect.poll(() => router.state.location.pathname).toBe("/projects/demo/runs/a");
});

test("an Insights link's filters show as removable chips above the total, and go into the query", async () => {
  const queries: URLSearchParams[] = [];
  server.use(
    http.get("/api/v1/projects/{project}/runs", ({ request, response }) => {
      queries.push(new URL(request.url).searchParams);
      return response(200).json([runRow({ id: "a" }), runRow({ id: "b" })], {
        headers: { "X-Total-Count": "23" },
      });
    }),
  );
  // `/projects/demo/runs?workflow=standard&stage=checks&failed_stage=checks&range=30d`
  const initial = parseRunsSearch({
    workflow: "standard",
    stage: "checks",
    failed_stage: "checks",
    range: "30d",
  });

  renderWithRouter(<Harness initial={initial} />);

  const chips = await screen.findByRole("group", { name: "From Insights" });
  expect(
    within(chips)
      .getAllByRole("button")
      .map((chip) => chip.getAttribute("aria-label")),
  ).toEqual([
    "Remove Workflow: standard",
    "Remove Range: 30 days",
    "Remove Stage: checks",
    "Remove Failed at stage: checks",
  ]);
  expect(await screen.findByText(/Showing 1–2 of/)).toHaveTextContent("Showing 1–2 of 23 runs");
  const query = queries[0];
  expect([query?.get("stage"), query?.get("failed_stage"), query?.get("workflow_type")]).toEqual([
    "checks",
    "checks",
    "standard",
  ]);
  expect(query?.get("since")).toMatch(/T00:00:00.000Z$/);

  fireEvent.click(within(chips).getByRole("button", { name: "Remove Stage: checks" }));
  expect(screen.getByTestId("search")).toHaveTextContent(
    '{"workflow":["standard"],"range":"30d","failed_stage":"checks"}',
  );

  const row = chips.closest("[data-tone]");
  fireEvent.click(within(row as HTMLElement).getByRole("button", { name: "Clear filters" }));
  expect(screen.getByTestId("search")).toHaveTextContent("{}");
  expect(screen.queryByRole("group", { name: "From Insights" })).not.toBeInTheDocument();
});

test("without an Insights filter there is no chip row, the workflow alone included", async () => {
  server.use(
    http.get("/api/v1/projects/{project}/runs", ({ response }) => response(200).json([runRow({})])),
  );
  renderWithRouter(<Harness initial={{ workflow: ["standard"] }} />);
  await screen.findByRole("table", { name: "Runs" });
  expect(screen.queryByRole("group", { name: "From Insights" })).not.toBeInTheDocument();
});

test("a paused run reads Paused in place of its stage, with why under it", async () => {
  const paused = { cause: "person", until: null, pool: "demo/local", machine_id: null } as const;
  const stage = { id: "implement", label: "Implement", status: "running" } as const;
  server.use(
    http.get("/api/v1/projects/{project}/runs", ({ response }) =>
      response(200).json([
        runRow({ id: "held", task_key: "task:held", current_stage: stage, paused }),
        runRow({ id: "free", task_key: "task:free", current_stage: stage }),
      ]),
    ),
  );

  renderWithRouter(<Harness />);

  const rows = (await screen.findAllByRole("row")).slice(1);
  expect(rows.map((row) => within(row).getAllByRole("cell")[0]?.textContent)).toEqual([
    "PausedUntil a person resumes pool local",
    "Implement",
  ]);
});
