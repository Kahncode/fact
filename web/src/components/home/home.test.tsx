import { screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { HomeView } from "@/components/home/home";
import { formatUntil } from "@/lib/format";
import { notification, runRow } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// Home's widgets from seeded API answers: `acme` is paused and every project waits for the usage limit.

const RESET = "2026-11-29T15:00:00Z";
const USAGE: Schemas["RunsHeld"] = { reason: "usage", until: RESET, detail: "five_hour at 97%" };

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

const PROJECTS = [
  project({
    paused: true,
    held: [{ reason: "paused", detail: "project acme is paused" }, USAGE],
  }),
  project({ id: 2, name: "shop", home_repo: "example/shop", held: [USAGE] }),
];

const WEEK: Schemas["Insights"] = {
  from: "2026-11-23T00:00:00Z",
  to: "2026-11-29T12:00:00Z",
  runs: 7,
  days: [
    { day: "2026-11-28", merged_by_fact: 2, merged_after_review: 1, failed: 1, other: 0 },
    { day: "2026-11-29", merged_by_fact: 0, merged_after_review: 0, failed: 2, other: 1 },
  ],
  merged_days: [
    { day: "2026-11-28", no_person: 2, needed_person: 1 },
    { day: "2026-11-29", no_person: 0, needed_person: 0 },
  ],
  tasks_done: 3,
  cost_usd: "12.40",
  cost_unknown_steps: 0,
  cost_per_task_usd: "4.1333",
  needed_person_share: 0.5,
  auto_merged_share: 2 / 3,
  stages: [],
};

function planned(projectName: string, key: string, hold: Schemas["Hold"] | null) {
  return {
    task: {
      project: projectName,
      task_key: key,
      task_id: key,
      priority: "medium",
      effective_priority: "high",
      depth: 0,
      failed_runs: 0,
      incompatible: "",
      waiting_on: [],
    },
    hold,
    detail: "",
  } satisfies Schemas["PlannedTask"];
}

function seed() {
  server.use(
    http.get("/api/v1/projects", ({ response }) => response(200).json(PROJECTS)),
    http.get("/api/v1/notifications", ({ query, response }) =>
      response(200).json(
        query.get("resolved") === "false"
          ? [notification({ id: 4, title: "task:acme-1 waits for you at gate approve_plan-1" })]
          : [],
      ),
    ),
    http.get("/api/v1/notifications/count", ({ response }) => response(200).json({ count: 1 })),
    http.get("/api/v1/projects/{project}/insights", ({ response }) =>
      response(200).json({ ...WEEK, project: "acme" }),
    ),
    http.get("/api/v1/insights", ({ response }) => response(200).json({ ...WEEK, runs: 9 })),
    http.get("/api/v1/runs", ({ response }) =>
      response(200).json([
        runRow({ id: "a", task_key: "task:acme-2", status: "running" }),
        runRow({ id: "b", task_key: "task:acme-0", status: "finished", outcome: "failed" }),
      ]),
    ),
    http.get("/api/v1/scheduler/preview", ({ response }) =>
      response(200).json({
        requests: [
          {
            request: {
              project: "acme",
              task_key: "task:acme-2",
              run_id: "a",
              asked_at: "2026-11-29T11:00:00Z",
            },
            hold: "cap",
            detail: "",
          },
        ],
        tasks: [planned("shop", "task:shop-1", null), planned("acme", "task:acme-3", "paused")],
      }),
    ),
  );
}

test("a project's Home shows its banners, inbox, numbers, running runs and what is up next", async () => {
  seed();

  renderWithRouter(<HomeView project="acme" />);

  const held = await screen.findByRole("region", { name: "What holds new runs" });
  const banners = within(held).getAllByRole("status");
  // The paused banner tops every page of the project (`ProjectLayout`), so Home leaves it out.
  expect(banners.map((banner) => banner.textContent)).toEqual([
    expect.stringContaining("Waiting for the Claude usage limit until"),
  ]);
  const until = within(held).getByRole("time");
  expect(until).toHaveAttribute("dateTime", "2026-11-29T15:00:00.000Z");
  expect(until).toHaveTextContent(formatUntil(new Date(RESET)));

  const inbox = await screen.findByRole("list", { name: "Waiting on you" });
  expect(within(inbox).getByRole("link")).toHaveAttribute("href", "/acme/inbox?item=4");
  expect(await screen.findByRole("group", { name: "Runs" })).toHaveTextContent("7");
  expect(screen.getByRole("img", { name: /^Runs per day: 7 runs/ })).toBeInTheDocument();
  expect(screen.getByRole("img", { name: /^PRs merged per day: 3 PRs/ })).toBeInTheDocument();

  const running = await screen.findByRole("table", { name: "Running now" });
  expect(within(running).getAllByRole("row")).toHaveLength(2); // the header and the running run
  expect(running).toHaveTextContent("task:acme-2");

  const next = await screen.findByRole("list", { name: "Up next" });
  expect(
    within(next)
      .getAllByRole("listitem")
      .map((item) => item.textContent),
  ).toEqual(["task:acme-2run asks for a slotRunner pool full", "task:acme-3highProject paused"]);
});

test("Home across projects adds up every project and shows the usage limit once", async () => {
  seed();

  renderWithRouter(<HomeView />);

  expect(await screen.findByRole("group", { name: "Runs" })).toHaveTextContent("9");
  const held = await screen.findByRole("region", { name: "What holds new runs" });
  expect(
    within(held)
      .getAllByRole("status")
      .map((banner) => banner.textContent),
  ).toEqual([
    expect.stringContaining("acme is paused"),
    expect.stringContaining("Waiting for the Claude usage limit"),
  ]);
  const next = await screen.findByRole("list", { name: "Up next" });
  expect(
    within(next)
      .getAllByRole("listitem")
      .map((item) => item.textContent),
  ).toEqual([
    "task:acme-2acmerun asks for a slotRunner pool full", // served before any new task
    "task:shop-1shophighStarts next",
    "task:acme-3acmehighProject paused",
  ]);
  const inbox = await screen.findByRole("list", { name: "Waiting on you" });
  expect(within(inbox).getByRole("link")).toHaveAttribute("href", "/?item=4");
});
