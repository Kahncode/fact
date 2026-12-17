import { fireEvent, screen, within } from "@testing-library/react";
import { useState } from "react";
import { expect, test } from "vitest";

import { AllTasks } from "@/components/tasks/tasks-all";
import type { TasksSearch } from "@/lib/tasks-search";
import { task } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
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

function serve(scopes: (string | null)[], tasks = [READY, BUG, DONE]) {
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ query, response }) => {
      scopes.push(query.get("scope"));
      return response(200).json(tasks);
    }),
    http.get("/api/v1/projects/{project}/tracker", ({ query, response }) =>
      response(200).json({
        task_source_type: "github",
        tasks_url: "https://github.com/acme/app/issues",
        search_url: `https://github.com/acme/app/issues?q=${query.get("text") ?? ""}`,
      }),
    ),
  );
}

const keys = () =>
  [...document.querySelectorAll<HTMLElement>("tbody tr")].map((row) => row.dataset.task);

test("All tasks lists open or closed tasks in the Queue's table, with their run totals and only other labels", async () => {
  const scopes: (string | null)[] = [];
  serve(scopes);
  renderWithRouter(<Page />);

  const table = await screen.findByRole("table", { name: "Open tasks" });
  expect(screen.getByRole("button", { name: "2 Open" })).toHaveAttribute("aria-pressed", "true");
  expect(scopes).toContain("all");
  expect(keys()).toEqual([READY.key, BUG.key]); // by priority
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

test("the search and filters narrow fact's copy, and offer the same search in the task tracker", async () => {
  serve([]);
  renderWithRouter(<Page initial={{ text: "bug" }} />);

  await screen.findByText("A bug");
  expect(screen.queryByText("Ready task")).toBeNull();
  const notice = screen.getByRole("note");
  expect(
    await within(notice).findByRole("link", { name: /open this search in the task tracker/ }),
  ).toHaveAttribute("href", "https://github.com/acme/app/issues?q=bug");

  fireEvent.change(screen.getByRole("searchbox"), { target: { value: "" } });
  fireEvent.change(screen.getByRole("combobox", { name: "Label" }), {
    target: { value: "ui" },
  });
  expect(keys()).toEqual([READY.key]);
});

test("a human task is found by its type, and the Label filter lists only labels no other filter covers", async () => {
  const human = task({
    key: "gh:acme/app#4",
    id: "4",
    title: "Create the account",
    type: "feature", // what the API reads without a work type
    labels: ["fact:needs-human", "type:human", "type:epic", "priority:low", "complexity:trivial"],
  });
  serve([], [READY, BUG, human]);
  renderWithRouter(<Page />);

  await screen.findByText("Create the account");
  const options = within(screen.getByRole("combobox", { name: "Label" })).getAllByRole("option");
  expect(options.map((option) => option.textContent)).toEqual(["Any", "type:epic", "ui"]);

  const type = screen.getByRole("combobox", { name: "Type" });
  fireEvent.change(type, { target: { value: "human" } });
  expect(keys()).toEqual([human.key]);
  fireEvent.change(type, { target: { value: "feature" } });
  expect(keys()).toEqual([READY.key]);
});

test("a click anywhere in a row opens fact's page of the task", async () => {
  serve([]);
  const { router } = renderWithRouter(<Page />);

  const row = (await screen.findByText("A bug")).closest("tr") as HTMLElement;
  fireEvent.click(within(row).getByText("Planned"));
  await expect
    .poll(() => router.state.location.pathname)
    .toBe(`/projects/acme/tasks/${encodeURIComponent("gh:acme/app#2")}`);
});

test("the Status filter picks one state; Done lists the closed tasks", async () => {
  serve([]);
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
    "Needs you",
    "In review",
    "Done",
    "Dropped",
  ]);
  await screen.findByText("A bug");
  fireEvent.change(status, { target: { value: "planned" } });
  expect(keys()).toEqual([BUG.key]);

  fireEvent.change(status, { target: { value: "done" } });
  expect(await screen.findByRole("table", { name: "Closed tasks" })).toBeInTheDocument();
  expect(keys()).toEqual([DONE.key]);
});
