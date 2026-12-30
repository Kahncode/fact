import { fireEvent, screen, within } from "@testing-library/react";
import { useState } from "react";
import { expect, test } from "vitest";

import { TASKS_PAGE } from "@/api/task-list-queries";
import { AllTasks } from "@/components/tasks/tasks-all";
import { manyTasks } from "@/components/tasks/tasks-list.fixtures";
import type { TasksSearch } from "@/lib/tasks-search";
import { task } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { stubScrolling } from "@/test/scrolling";
import { http, server } from "@/test/server";

const PR = { repo: "acme/app", number: 12, url: "https://github.com/acme/app/pull/12" };
const READY = task({
  title: "Ready task",
  priority: "high",
  labels: ["fact:ready", "ui"],
  totals: {
    runs: 2,
    machine_seconds: 90,
    human_wait_seconds: 0,
    cost_usd: "1.75",
    cost_unknown_steps: 1,
  },
  last_run: {
    id: "r1",
    status: "finished",
    outcome: "failed",
    created_at: "2026-11-29T09:00:00Z",
    prs: [{ ...PR, state: "open", merge_review: null }],
  },
});
const BUG = task({
  key: "gh:acme/app#2",
  id: "2",
  title: "A bug",
  type: "bug",
  labels: ["fact:planned", "type:bug"],
  state: "planned",
  queue: "not_ready",
  position: null,
});
const DONE = task({
  key: "gh:acme/app#3",
  id: "3",
  title: "Done task",
  state: "closed",
  close_reason: "completed",
  queue: null,
  position: null,
  last_run: {
    id: "r3",
    status: "finished",
    outcome: "succeeded",
    created_at: "2026-11-29T09:00:00Z",
    prs: [{ ...PR, number: 13, state: "merged", merge_review: null }],
  },
});

function Page({ initial = {} }: { initial?: TasksSearch }) {
  const [search, setSearch] = useState<TasksSearch>({ view: "all", ...initial });
  return <AllTasks project="acme" search={search} onSearchChange={setSearch} />;
}

/** Serve the open and closed tasks as the API does, a page at a time; return the queries asked. */
function serve(open = [READY, BUG], closed = [DONE]): URLSearchParams[] {
  const asked: URLSearchParams[] = [];
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ query, request, response }) => {
      asked.push(new URL(request.url).searchParams);
      const offset = Number(query.get("offset"));
      const all = query.get("scope") === "closed" ? closed : open;
      return response(200).json({
        tasks: all.slice(offset, offset + TASKS_PAGE),
        total: all.length,
        open: open.length,
        closed: closed.length,
      });
    }),
    http.get("/api/v1/projects/{project}/task-labels", ({ response }) =>
      response(200).json(["complexity:trivial", "fact:ready", "type:epic", "type:human", "ui"]),
    ),
    http.get("/api/v1/projects/{project}/tracker", ({ query, response }) =>
      response(200).json({
        task_source_type: "github",
        tasks_url: "https://github.com/acme/app/issues",
        search_url: `https://github.com/acme/app/issues?q=${query.get("text") ?? ""}`,
      }),
    ),
  );
  return asked;
}

const keys = () =>
  [...document.querySelectorAll<HTMLElement>("tbody tr")].map((row) => row.dataset.task);

test("All tasks lists open or closed tasks in the Queue's table, with their run totals and only other labels", async () => {
  serve();
  renderWithRouter(<Page />);

  const table = await screen.findByRole("table", { name: "Open tasks" });
  expect(screen.getByRole("button", { name: "2 Open" })).toHaveAttribute("aria-pressed", "true");
  expect(keys()).toEqual([READY.key, BUG.key]);
  expect(
    within(table)
      .getAllByRole("columnheader")
      .map((th) => th.textContent),
  ).toEqual(["Task", "Status", "Priority", "Type", "Runs"]);
  const row = within(table).getByText("Ready task").closest("tr") as HTMLElement;
  expect(row).toHaveTextContent("2 runs1m 30s$1.75+?"); // machine time, and an unknown cost
  expect(row).toHaveTextContent("feature · standard");
  expect(within(row).getByRole("list", { name: "Labels" })).toHaveTextContent(/^ui$/); // fact's own hidden

  fireEvent.click(screen.getByRole("button", { name: "1 Closed" }));
  expect(await screen.findByRole("table", { name: "Closed tasks" })).toBeInTheDocument();
  expect(keys()).toEqual([DONE.key]);
  expect(screen.getByText("Done task").closest("tr")).toHaveTextContent("Done#13"); // its merged PR
});

test("the search, the filters and the order go to the API, and the same search to the task tracker", async () => {
  const asked = serve();
  renderWithRouter(<Page initial={{ text: "bug" }} />);

  await screen.findByText("A bug");
  const notice = screen.getByRole("note");
  expect(
    await within(notice).findByRole("link", { name: /open this search in the task tracker/ }),
  ).toHaveAttribute("href", "https://github.com/acme/app/issues?q=bug");
  const label = screen.getByRole("combobox", { name: "Label" });
  await within(label).findByRole("option", { name: "ui" });
  const options = within(label).getAllByRole("option");
  expect(options.map((option) => option.textContent)).toEqual(["Any", "type:epic", "ui"]); // no other filter covers them

  fireEvent.change(label, { target: { value: "ui" } });
  fireEvent.change(screen.getByRole("combobox", { name: "Type" }), { target: { value: "human" } });
  fireEvent.change(screen.getByRole("combobox", { name: "Order" }), { target: { value: "cost" } });
  await expect
    .poll(() => Object.fromEntries(asked.at(-1) ?? []))
    .toEqual({
      scope: "open",
      text: "bug",
      label: "ui",
      type: "human",
      sort: "cost",
      limit: "30",
      offset: "0",
    });
});

test("the next page loads as the list's end scrolls into view", async () => {
  const scroll = stubScrolling();
  const asked = serve(manyTasks(TASKS_PAGE + 2));
  renderWithRouter(<Page />);

  await screen.findByText("Task 30");
  expect(screen.getByRole("button", { name: "32 Open" })).toBeInTheDocument();
  expect(screen.queryByText("Task 31")).toBeNull();
  scroll();
  expect(await screen.findByText("Task 32")).toBeInTheDocument();
  expect(asked.map((query) => query.get("offset"))).toEqual(["0", "30"]);
});

test("a planned task says which tasks wait on it", async () => {
  serve([{ ...BUG, blocks: [READY.key], related: [{ key: READY.key, shown_state: "ready" }] }]);
  renderWithRouter(<Page />);

  const row = (await screen.findByText("A bug")).closest("tr") as HTMLElement;
  expect(row).toHaveTextContent("Plannedblocks#1");
  expect(within(row).getByLabelText("Ready")).toBeInTheDocument();
});

test("a click anywhere in a row opens fact's page of the task", async () => {
  serve();
  const { router } = renderWithRouter(<Page />);

  const row = (await screen.findByText("A bug")).closest("tr") as HTMLElement;
  fireEvent.click(within(row).getByText("Planned"));
  await expect
    .poll(() => router.state.location.pathname)
    .toBe(`/projects/acme/tasks/${encodeURIComponent("gh:acme/app#2")}`);
});

test("the Status filter picks one state; Done lists the closed tasks", async () => {
  const asked = serve();
  renderWithRouter(<Page />);

  const status = await screen.findByRole("combobox", { name: "Status" });
  expect(
    within(status)
      .getAllByRole("option")
      .map((option) => option.textContent),
  ).toEqual([
    "All",
    "Idea",
    "Planning",
    "Planned",
    "Ready",
    "Running",
    "Paused",
    "Needs you",
    "In review",
    "Done",
    "Dropped",
  ]);
  await screen.findByText("A bug");
  fireEvent.change(status, { target: { value: "planned" } });
  await expect.poll(() => asked.at(-1)?.get("shown_state")).toBe("planned");

  fireEvent.change(status, { target: { value: "done" } });
  expect(await screen.findByRole("table", { name: "Closed tasks" })).toBeInTheDocument();
  expect(keys()).toEqual([DONE.key]);
});
