import { screen, within } from "@testing-library/react";
import { useState } from "react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { ProjectHomeView } from "@/components/home/home";
import { UserHome, type HomeSearch } from "@/components/home/user-home";
import { notification, runRow, task } from "@/test/fixtures";
import { asReader } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// Both homes from seeded API answers: `acme` has a question waiting, a run going and one closed task; `shop` has a
// run going.

function project(fields: Partial<Schemas["ProjectOut"]>): Schemas["ProjectOut"] {
  return {
    id: 1,
    name: "acme",
    home_repo: "example/acme",
    status: "active",
    repositories: [],
    paused: false,
    visibility: "private",
    access: "write",
    open_runs: 0,
    first_sync_requested: false,
    ...fields,
  };
}

const WEEK: Schemas["Insights"] = {
  from: "2026-11-23T00:00:00Z",
  to: "2026-11-29T12:00:00Z",
  runs: 7,
  days: [{ day: "2026-11-29", auto_merged: 1, human_review: 0, failed: 1, other: 0 }],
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
  task({ key: "gh:acme/app#2", id: "2", title: "Busy task", state: "running", queue: "running" }),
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

const ACTIVITY = { running: 0, next_up: 0, failed_runs: 0, cost_usd: "0", cost_unknown_steps: 0 };

function activity(name: string, fields: Partial<Schemas["ProjectActivity"]>) {
  const days = ["23", "24", "25", "26", "27", "28", "29"].map((day) => ({
    day: `2026-11-${day}`,
    prs: 0,
  }));
  return { ...ACTIVITY, project: name, merged_days: days, ...fields };
}

/** The runs in progress: `acme`'s (project 1) and `shop`'s. */
const RUNS = [
  runRow({
    id: "a",
    task_key: "gh:acme/app#2",
    task_title: "Busy task",
    status: "waiting",
  }),
  runRow({ id: "b", project_id: 2, task_key: "gh:shop/web#3", task_title: "Shop task" }),
  runRow({ id: "q", task_key: "gh:acme/app#1", task_title: "Asks", status: "waiting" }),
];

const ITEMS = [notification({ id: 4, task_key: "gh:acme/app#1", run_id: "q", title: "question" })];

/** Seed the API; return the query of every Finished request and the project of every inbox list, in order. */
function seed(): { finished: string[]; inbox: (string | null)[] } {
  const finished: string[] = [];
  const inbox: (string | null)[] = [];
  server.use(
    http.get("/api/v1/project-activity", ({ response }) =>
      response(200).json([
        activity("acme", { running: 2, next_up: 1, merged_days: [{ day: "2026-11-29", prs: 3 }] }),
        activity("shop", {}),
      ]),
    ),
    http.get("/api/v1/projects", ({ response }) =>
      response(200).json([
        project({}),
        project({ id: 2, name: "shop", home_repo: "example/shop" }),
        // the factory project, listed to a factory admin: the switcher's, never a card on Home
        project({ id: 3, name: "_factory", home_repo: "example/fact" }),
      ]),
    ),
    http.get("/api/v1/notifications", ({ query, response }) => {
      if (query.get("resolved") === "false" && query.get("limit") === null) inbox.push(null);
      return response(200).json({ items: ITEMS, count: ITEMS.length });
    }),
    // one project's Inbox, under the project: what its home reads, whoever reads the project
    http.get("/api/v1/projects/{project}/notifications", ({ params, query, response }) => {
      if (query.get("resolved") === "false" && query.get("limit") === "200")
        inbox.push(params.project);
      return response(200).json({ items: ITEMS, count: ITEMS.length });
    }),
    http.get("/api/v1/projects/{project}/insights", ({ response }) =>
      response(200).json({ ...WEEK, project: "acme" }),
    ),
    http.get("/api/v1/runs", ({ response }) => response(200).json(RUNS)),
    http.get("/api/v1/projects/{project}/runs", ({ params, response }) =>
      response(200).json(RUNS.filter((run) => params.project !== "acme" || run.project_id === 1)),
    ),
    http.get("/api/v1/projects/{project}/tasks", ({ params, query, response }) => {
      if (query.get("scope") !== "closed") return response(200).json(OPEN);
      finished.push(`${params.project} limit=${query.get("limit") ?? ""}`);
      return response(200).json(params.project === "acme" ? [CLOSED] : []);
    }),
  );
  return { finished, inbox };
}

function Home() {
  const [search, setSearch] = useState<HomeSearch>({});
  return <UserHome search={search} onSearch={setSearch} />;
}

test("the user home: project cards lead to their project, those needing you first; the inbox has no project switcher", async () => {
  const { inbox } = seed();

  renderWithRouter(<Home />);

  const projects = await screen.findByRole("region", { name: "Your projects" });
  const cards = await within(projects).findAllByRole("link", { name: /need you/ });
  expect(cards.map((card) => card.getAttribute("href"))).toEqual([
    "/projects/acme",
    "/projects/shop",
  ]);
  // only the question needs you
  await within(projects).findByText(/2 running · 1 next/);
  expect(cards[0]).toHaveTextContent(/^acme→1 need you · 2 running · 1 next3 merged this week/);
  expect(within(projects).getByRole("link", { name: "All projects →" })).toHaveAttribute(
    "href",
    "/projects",
  );

  expect(screen.queryByRole("group", { name: "Project" })).not.toBeInTheDocument();
  // every project's inbox, each row naming its project
  await screen.findByRole("region", { name: "Inbox items" });
  expect(new Set(inbox)).toEqual(new Set([null]));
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
    // the task waiting on you (Asks#1) is in Needs you, not here
    expect.stringMatching(/^Busy task#2Implement/),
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
    "Held 2:1 needs you1 waiting on other tasks",
  );
  expect(await screen.findByRole("group", { name: "Runs" })).toHaveTextContent("7");
  // a project's week adds its cost and human actions per day, which the user home leaves to each project
  expect(screen.getByRole("heading", { name: "Cost per day" })).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "Human actions per day" })).toBeInTheDocument();

  // each heading opens the page that lists it all
  expect(screen.getByRole("link", { name: /^Inbox/ })).toHaveAttribute(
    "href",
    "/projects/acme/inbox",
  );
  expect(screen.getByRole("link", { name: /^Queue/ })).toHaveAttribute(
    "href",
    "/projects/acme/tasks",
  );
  expect(await screen.findByRole("link", { name: /^Recently finished/ })).toHaveAttribute(
    "href",
    "/projects/acme/tasks?view=finished",
  );
  expect(screen.getByRole("link", { name: /^Last 7 days/ })).toHaveAttribute(
    "href",
    "/projects/acme/insights?range=7d",
  );
});

test("a public view of a project's home has its Queue and its Inbox, read under the project", async () => {
  const { inbox } = seed();

  renderWithRouter(asReader(<ProjectHomeView project="acme" />));

  expect(await screen.findByRole("list", { name: "Next up" })).toBeInTheDocument();
  expect(await screen.findByRole("list", { name: "Running" })).toBeInTheDocument();
  expect(await screen.findByRole("heading", { name: /^Inbox/ })).toBeInTheDocument();
  expect(new Set(inbox)).toEqual(new Set(["acme"]));
});
