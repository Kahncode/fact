import { screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { ProjectHomeView, UserHomeView } from "@/components/home/home";
import { notification, runRow, task } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// Both homes from seeded API answers: `acme` has a question waiting, a run paused on the usage limit and one closed
// task; `shop` has a run going.

function project(fields: Partial<Schemas["ProjectOut"]>): Schemas["ProjectOut"] {
  return {
    id: 1,
    name: "acme",
    home_repo: "example/acme",
    repositories: [],
    paused: false,
    ...fields,
  };
}

const WEEK: Schemas["Insights"] = {
  from: "2026-11-23T00:00:00Z",
  to: "2026-11-29T12:00:00Z",
  runs: 7,
  days: [{ day: "2026-11-29", merged_by_fact: 1, merged_after_review: 0, failed: 1, other: 0 }],
  merged_days: [{ day: "2026-11-29", no_person: 1, needed_person: 0 }],
  cost_days: [],
  action_days: [],
  tasks_done: 3,
  cost_usd: "12.40",
  cost_unknown_steps: 0,
  cost_per_task_usd: "4.1333",
  needed_person_share: 0.5,
  auto_merged_share: 1,
  stages: [],
  tokens: { uncached_input: 0, cache_read: 0, cache_write: 0, output: 0 },
  models: [],
};

const CLOSED = task({
  key: "gh:acme/app#20",
  id: "20",
  title: "Copy buttons",
  state: "closed",
  queue: null,
  position: null,
  close_reason: "completed",
  closed_at: "2026-11-29T10:00:00Z",
  totals: {
    runs: 2,
    machine_seconds: 1500,
    human_wait_seconds: 600,
    cost_usd: "1.75",
    cost_unknown_steps: 1,
  },
});

const OPEN = [
  task({ key: "gh:acme/app#2", id: "2", title: "Paused task", state: "running", queue: "running" }),
  task({ key: "gh:acme/app#5", id: "5", title: "First up", queue: "next", position: 1 }),
  task({ key: "gh:acme/app#6", id: "6", title: "Second up", queue: "next", position: 2 }),
  task({
    key: "gh:acme/app#7",
    id: "7",
    title: "After the first",
    state: "blocked",
    queue: "held",
    position: null,
    task_hold: "dependency",
    blocked_by: ["gh:acme/app#5"],
  }),
  task({ key: "gh:acme/app#8", id: "8", queue: "held", position: null, task_hold: "needs_human" }),
  task({
    key: "gh:acme/app#9",
    id: "9",
    queue: "held",
    position: null,
    task_hold: "dependency",
    blocked_by: ["gh:acme/app#99"],
  }),
];

/** Seed the API; return the query of every Finished request, in order. */
function seed(): string[] {
  const finished: string[] = [];
  server.use(
    http.get("/api/v1/projects", ({ response }) =>
      response(200).json([
        project({}),
        project({ id: 2, name: "shop", home_repo: "example/shop" }),
      ]),
    ),
    http.get("/api/v1/notifications", ({ response }) =>
      response(200).json([
        notification({ id: 4, task_key: "gh:acme/app#1", run_id: "q", title: "question" }),
        notification({ id: 5, kind: "usage_wait", task_key: "gh:acme/app#2", run_id: "a" }),
      ]),
    ),
    http.get("/api/v1/projects/{project}/insights", ({ response }) =>
      response(200).json({ ...WEEK, project: "acme" }),
    ),
    http.get("/api/v1/insights", ({ response }) => response(200).json({ ...WEEK, runs: 9 })),
    http.get("/api/v1/runs", ({ query, response }) =>
      response(200).json(
        [
          runRow({
            id: "a",
            task_key: "gh:acme/app#2",
            task_title: "Paused task",
            status: "waiting",
          }),
          runRow({ id: "b", project_id: 2, task_key: "gh:shop/web#3", task_title: "Shop task" }),
          runRow({ id: "q", task_key: "gh:acme/app#1", task_title: "Asks", status: "waiting" }),
        ].filter((run) => query.get("project") !== "acme" || run.project_id === 1),
      ),
    ),
    http.get("/api/v1/projects/{project}/tasks", ({ params, query, response }) => {
      if (query.get("scope") !== "closed") return response(200).json(OPEN);
      finished.push(`${params.project} limit=${query.get("limit") ?? ""}`);
      return response(200).json(params.project === "acme" ? [CLOSED] : []);
    }),
  );
  return finished;
}

test("the user home: what needs you opens in your inbox, what runs, and what finished last", async () => {
  const finished = seed();

  renderWithRouter(<UserHomeView />);

  // the usage-limit wait is not asked of you: it is a run in flight, paused
  const needs = await screen.findByRole("list", { name: "Needs you" });
  expect(within(needs).getAllByRole("link")).toHaveLength(1);
  expect(within(needs).getByRole("link")).toHaveAttribute("href", "/inbox?item=4");
  // each heading opens the page that lists it all: your inbox, the runs; Finished has no page across projects
  expect(screen.getByRole("link", { name: /^Needs you/ })).toHaveAttribute("href", "/inbox");
  expect(screen.getByRole("link", { name: /^Running/ })).toHaveAttribute("href", "/runs");

  // the task waiting on you is under Needs you, not repeated here
  const running = await screen.findByRole("list", { name: "Running" });
  expect(
    within(running)
      .getAllByRole("listitem")
      .map((row) => row.textContent),
  ).toEqual([
    expect.stringMatching(/^Paused taskacme#2.*Paused on usage limit/),
    expect.stringMatching(/^Shop taskshop#3.*Implement/),
  ]);

  const done = await screen.findByRole("table", { name: "Finished" });
  expect(within(done).getAllByRole("row")[1]).toHaveTextContent(
    /#20.*Copy buttonsacmeCompletedmedium2 runs25m 00s\$1\.75\+\?/,
  );
  expect(finished).toEqual(["acme limit=5", "shop limit=5"]);
  expect(screen.queryByRole("link", { name: /^Recently finished/ })).toBeNull();

  expect(await screen.findByRole("group", { name: "Runs" })).toHaveTextContent("9");
  expect(screen.queryByRole("heading", { name: "Cost per day" })).toBeNull();
  expect(screen.getByRole("navigation", { name: "Projects" })).toHaveTextContent(
    "acme1 need youshop0 need you",
  );
});

test("a project's Queue: what runs and what it does, what is up next in order, and what is held", async () => {
  seed();

  renderWithRouter(<ProjectHomeView project="acme" />);

  const running = await screen.findByRole("list", { name: "Running" });
  expect(
    within(running)
      .getAllByRole("listitem")
      .map((row) => row.textContent),
  ).toEqual([
    expect.stringMatching(/^Paused task#2.*Paused on usage limit/),
    expect.stringMatching(/^Asks#1.*Waiting for you/), // a project's Queue lists the tasks waiting on you too
  ]);

  const next = await screen.findByRole("list", { name: "Next up" });
  expect(
    within(next)
      .getAllByRole("listitem")
      .map((row) => row.textContent),
  ).toEqual([
    expect.stringMatching(/^1First up#5/),
    expect.stringMatching(/^2Second up#6/),
    expect.stringMatching(/^3After the first#7.*after #5/),
  ]);
  expect(within(next).getAllByRole("link", { name: "#5" })).toHaveLength(2); // its row, and "after #5"
  expect(screen.getByText(/^Held/).parentElement).toHaveTextContent(
    "Held 2:1 needs a person1 waits on a dependency",
  );
  expect(await screen.findByRole("group", { name: "Runs" })).toHaveTextContent("7");
  // a project's week adds its cost and human actions per day, which the user home leaves to each project
  expect(screen.getByRole("heading", { name: "Cost per day" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Human actions per day" })).toBeInTheDocument();

  // each heading opens the page that lists it all
  expect(screen.getByRole("link", { name: /^Needs you/ })).toHaveAttribute("href", "/acme/inbox");
  expect(screen.getByRole("link", { name: /^Queue/ })).toHaveAttribute("href", "/acme/tasks");
  expect(await screen.findByRole("link", { name: /^Recently finished/ })).toHaveAttribute(
    "href",
    "/acme/tasks?view=finished",
  );
  expect(screen.getByRole("link", { name: /^Last 7 days/ })).toHaveAttribute(
    "href",
    "/acme/insights?range=7d",
  );
});
