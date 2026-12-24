import { screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { TasksPage } from "@/routes/tasks";
import { task, taskPage } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

const SOON = new Date(Date.now() + 2 * 3_600_000).toISOString();
const LATER = new Date(Date.now() + 3 * 86_400_000).toISOString();

const NIGHTLY = task({
  key: "fact:acme/nightly",
  id: "nightly",
  title: "Nightly bump",
  url: null,
  labels: [],
  state: "planned",
  queue: "not_ready",
  position: null,
  schedule: {
    cron: "0 3 * * *",
    next_fire: SOON,
    next_fire_from: "temporal",
    file: ".fact/schedules/nightly.yaml",
    file_url: "https://github.com/acme/app/blob/HEAD/.fact/schedules/nightly.yaml",
  },
  last_run: {
    id: "r1",
    status: "finished",
    outcome: "succeeded",
    created_at: "2026-11-29T03:00:00Z",
  },
});
const WEEKLY = task({
  key: "fact:acme/weekly",
  id: "weekly",
  title: "Weekly audit",
  url: null,
  labels: ["fact:needs-human"],
  state: "needs_human",
  queue: "held",
  position: null,
  task_hold: "needs_human",
  schedule: {
    cron: "0 6 * * 1",
    next_fire: LATER,
    next_fire_from: "cron",
    file: ".fact/schedules/weekly.yaml",
    file_url: "https://github.com/acme/app/blob/HEAD/.fact/schedules/weekly.yaml",
  },
  last_run: {
    id: "r2",
    status: "finished",
    outcome: "stopped",
    created_at: "2026-11-24T06:00:00Z",
  },
});
const ISSUE = task({ title: "An issue" });

test("the Scheduled view, between Queue and All tasks, lists each scheduled task's cron, next fire, last run and status", async () => {
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage([ISSUE, WEEKLY, NIGHTLY])),
    ),
  );
  renderWithRouter(
    <TasksPage project="acme" search={{ view: "scheduled" }} onSearchChange={() => undefined} />,
  );

  const views = await screen.findByRole("navigation", { name: "Tasks" });
  const links = within(views).getAllByRole("link");
  expect(links.map((link) => link.textContent)).toEqual([
    "Queue",
    "Scheduled",
    "All tasks",
    "Finished",
  ]);
  expect(links.map((link) => link.getAttribute("href"))).toEqual([
    "/projects/acme/tasks",
    "/projects/acme/tasks?view=scheduled",
    "/projects/acme/tasks?view=all",
    "/projects/acme/tasks?view=finished",
  ]);
  // one icon each, none the same
  expect(new Set(links.map((link) => link.querySelector("svg")?.getAttribute("class"))).size).toBe(
    4,
  );
  expect(within(views).getByRole("link", { name: "Scheduled" })).toHaveAttribute(
    "aria-current",
    "page",
  );
  const table = await screen.findByRole("table", { name: "Scheduled tasks" });
  expect(
    within(table)
      .getAllByRole("columnheader")
      .map((th) => th.textContent),
  ).toEqual(["Task", "Cron", "Next fire", "Last run", "Status"]);
  const rows = within(table).getAllByRole("row").slice(1);
  expect(rows.map((row) => row.dataset.task)).toEqual([NIGHTLY.key, WEEKLY.key]); // soonest fire first

  const [nightly, weekly] = rows as [HTMLElement, HTMLElement];
  expect(nightly).toHaveTextContent("0 3 * * * UTCAt 03:00");
  expect(nightly).toHaveTextContent("in 2 hours");
  expect(within(nightly).getByRole("link", { name: "Succeeded" })).toBeInTheDocument();
  expect(nightly).toHaveTextContent(/Ready$/);
  expect(weekly).toHaveTextContent("0 6 * * 1 UTCAt 06:00, only on Monday");
  expect(weekly).toHaveTextContent("in 3 days(from the cron)");
  expect(within(weekly).getByRole("link", { name: "Stopped" })).toBeInTheDocument();
  expect(weekly).toHaveTextContent(/Needs yourun stopped$/);
});

test("a running task comes first, then a due one, each saying so in its status and next fire", async () => {
  const running = task({
    ...NIGHTLY,
    key: "fact:acme/busy",
    id: "busy",
    title: "Busy report",
    queue: "running",
    last_run: { id: "r3", status: "running", outcome: null, created_at: "2026-11-30T03:00:00Z" },
  });
  const due = task({
    ...NIGHTLY,
    key: "fact:acme/due",
    id: "due",
    title: "Due report",
    queue: "next",
    position: 2,
    last_run: null,
  });
  server.use(
    http.get("/api/v1/projects/{project}/tasks", ({ response }) =>
      response(200).json(taskPage([WEEKLY, NIGHTLY, due, running])),
    ),
  );
  renderWithRouter(
    <TasksPage project="acme" search={{ view: "scheduled" }} onSearchChange={() => undefined} />,
  );

  const table = await screen.findByRole("table", { name: "Scheduled tasks" });
  const rows = within(table).getAllByRole("row").slice(1);
  expect(rows.map((row) => row.dataset.task)).toEqual([
    running.key,
    due.key,
    NIGHTLY.key,
    WEEKLY.key,
  ]);
  expect(rows[0]).toHaveTextContent("Running now");
  expect(within(table).getByRole("link", { name: "Running" })).toBeInTheDocument();
  expect(rows[1]).toHaveTextContent("Due now");
  expect(rows[1]).toHaveTextContent(/Ready#2 in queue$/);
});
