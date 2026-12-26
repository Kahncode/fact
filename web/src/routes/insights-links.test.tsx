import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { InsightsPage } from "@/routes/insights";
import { drillOf } from "@/test/drill";
import { PROJECT, WORKFLOWS } from "@/test/project-insights";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// The project overview's counts as links to the runs behind them (docs/spec/ui-insights.md, Insights
// navigation, drill-down and numbers), against its seeded numbers (`test/project-insights.ts`).

const WINDOW = { path: "/projects/acme/runs", range: "7d" };

function open() {
  server.use(
    http.get("/api/v1/projects/{project}/workflows", ({ response }) =>
      response(200).json(WORKFLOWS),
    ),
    http.get("/api/v1/projects/{project}/insights", ({ response }) => response(200).json(PROJECT)),
  );
  renderWithRouter(
    <InsightsPage project="acme" search={{ range: "7d" }} onSearchChange={() => undefined} />,
  );
}

function tile(name: string) {
  return within(screen.getByRole("group", { name }));
}

function region(name: string) {
  return within(screen.getByRole("region", { name }));
}

test("Runs, Needed a human and the auto merged share link to their runs; Tasks done and the costs do not", async () => {
  open();
  await screen.findByRole("group", { name: "Runs" });

  expect(drillOf(tile("Runs").getByRole("link", { name: "7" }))).toEqual(WINDOW);
  expect(drillOf(tile("Needed a human").getByRole("link", { name: "50%" }))).toEqual({
    ...WINDOW,
    needed_person: true,
  });
  expect(drillOf(tile("Auto merged").getByRole("link", { name: "67%" }))).toEqual({
    ...WINDOW,
    merge: "auto_merged",
  });
  for (const plain of ["Tasks done", "Total cost", "Average cost per task"]) {
    expect(tile(plain).queryByRole("link")).toBeNull();
  }
});

test("a day's segment opens that day's runs of its bucket, a legend entry the window's", async () => {
  open();
  await screen.findByRole("group", { name: "Runs" });

  const runs = region("Runs per day");
  expect(drillOf(runs.getByRole("link", { name: "Nov 28, Failed: 2 runs" }))).toEqual({
    ...WINDOW,
    day: "2026-11-28",
    bucket: "failed",
  });
  expect(drillOf(runs.getByRole("link", { name: /^Human review/ }))).toEqual({
    ...WINDOW,
    bucket: "human_review",
  });
  const merged = region("Change sets merged per day");
  expect(
    drillOf(merged.getByRole("link", { name: "Nov 28, Human action: 1 change sets" })),
  ).toEqual({
    ...WINDOW,
    day: "2026-11-28",
    merged: "person",
  });
  expect(drillOf(merged.getByRole("link", { name: /^No human action/ }))).toEqual({
    ...WINDOW,
    merged: "no_person",
  });
  // a day with no run of a bucket has no segment to click
  expect(runs.queryByRole("link", { name: /^Nov 29, Failed/ })).toBeNull();
});

test("cost per day opens a day's runs most expensive first; human actions and tokens link nowhere", async () => {
  open();
  await screen.findByRole("group", { name: "Runs" });

  const cost = region("Cost per day");
  const day = cost.getByRole("link", { name: "Nov 27, most expensive runs first" });
  expect(drillOf(day)).toEqual({ ...WINDOW, cost_day: "2026-11-27", sort: "cost" });
  expect(drillOf(cost.getByRole("link", { name: "Daily cost" }))).toEqual({
    ...WINDOW,
    range_time: "cost",
    sort: "cost",
  });
  expect(cost.queryByRole("link", { name: "7-day average" })).toBeNull();
  // the keyboard reaches a day as the pointer does, and its tooltip says what a click opens
  fireEvent.focus(day);
  expect(cost.getByRole("tooltip")).toHaveTextContent("Click: most expensive runs first");

  expect(region("Human actions per day").queryByRole("link")).toBeNull();
  expect(
    within(screen.getByRole("table", { name: "Tokens per harness and model" })).queryByRole("link"),
  ).toBeNull();
});
