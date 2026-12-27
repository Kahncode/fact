import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { open as openInsights } from "@/components/insights/workflow-insights.fixtures";
import type { InsightsSearch } from "@/lib/insights";
import { drillOf } from "@/test/drill";
import { runRow } from "@/test/fixtures";
import { http, server } from "@/test/server";
import { WORKFLOW, WORKFLOWS } from "@/test/workflow-insights";

// A workflow's counts as links to the runs behind them (docs/spec/ui-insights.md, Insights navigation,
// drill-down and numbers), and the stage panel's Failed runs, against seeded numbers (`test/workflow-insights.ts`).

/** v2's runs of `standard` in the 30 days: what every link of the dashboard carries. */
const SCOPE = { path: "/projects/acme/runs", workflow: ["standard"], version: 2, range: "30d" };

/** Serves the dashboard, the Runs list answering `runs` of `total`; returns the Runs queries asked. */
function serve(runs: ReturnType<typeof runRow>[] = [], total = runs.length): URLSearchParams[] {
  const asked: URLSearchParams[] = [];
  server.use(
    http.get("/api/v1/projects/{project}/workflows", ({ response }) =>
      response(200).json(WORKFLOWS),
    ),
    http.get("/api/v1/projects/{project}/workflows/{workflow_type}/insights", ({ response }) =>
      response(200).json(WORKFLOW),
    ),
    http.get("/api/v1/projects/{project}/runs", ({ request, response }) => {
      asked.push(new URL(request.url).searchParams);
      return response(200).json(runs, { headers: { "X-Total-Count": String(total) } });
    }),
  );
  return asked;
}

async function open(search: InsightsSearch = { workflow: "standard", version: 2 }) {
  await openInsights(search);
}

function region(name: string) {
  return within(screen.getByRole("region", { name }));
}

async function openStage(name: RegExp) {
  const stages = await screen.findAllByRole("table", { name: /Stages|Not in the current version/ });
  const row = stages.flatMap((table) => within(table).queryAllByRole("row", { name }))[0];
  if (!row) throw new Error(`no stage row ${String(name)}`);
  fireEvent.click(row);
  return within(screen.getByRole("complementary", { name: /^Stage / }));
}

test("the Runs tile and the per-run charts link to their runs in the workflow, version and range; the per-day charts to every version's", async () => {
  serve();
  await open();

  const runs = within(await screen.findByRole("group", { name: "Runs" }));
  expect(drillOf(runs.getByRole("link"))).toEqual(SCOPE);
  expect(within(screen.getByRole("group", { name: "Succeeded" })).queryByRole("link")).toBeNull();

  // the runs and merges of every version, as the per-day charts count them
  const everyVersion = { path: SCOPE.path, workflow: SCOPE.workflow, range: SCOPE.range };
  const perDay = region("Runs per day");
  expect(drillOf(perDay.getByRole("link", { name: "Nov 28, Other: 1 runs" }))).toEqual({
    ...everyVersion,
    day: "2026-11-28",
    bucket: "other",
  });
  expect(drillOf(perDay.getByRole("link", { name: /^Auto merged/ }))).toEqual({
    ...everyVersion,
    bucket: "auto_merged",
  });
  const merged = region("Change sets merged per day");
  expect(
    drillOf(merged.getByRole("link", { name: "Nov 27, No human action: 1 change sets" })),
  ).toEqual({
    ...everyVersion,
    day: "2026-11-27",
    merged: "no_person",
  });
  expect(drillOf(merged.getByRole("link", { name: /^Human action/ }))).toEqual({
    ...everyVersion,
    merged: "person",
  });
  const time = region("How long a run takes");
  expect(drillOf(time.getByRole("link", { name: "Nov 29, slowest runs first" }))).toEqual({
    ...SCOPE,
    ended_day: "2026-11-29",
    sort: "duration",
  });
  expect(drillOf(time.getByRole("link", { name: "Median" }))).toEqual({
    ...SCOPE,
    range_time: "ended",
    sort: "duration",
  });
  const cost = region("What a run costs");
  expect(drillOf(cost.getByRole("link", { name: "Nov 29, most expensive runs first" }))).toEqual({
    ...SCOPE,
    ended_day: "2026-11-29",
    sort: "cost",
  });
  expect(drillOf(cost.getByRole("link", { name: "Median" }))).toEqual({
    ...SCOPE,
    range_time: "ended",
    sort: "cost",
  });

  // the graph's nodes open the panel, a version's row picks the version: neither links to Runs
  const toRuns = (links: HTMLElement[]) =>
    links.filter((link) => link.getAttribute("href")?.includes("/runs"));
  expect(toRuns(region("Workflow graph").queryAllByRole("link"))).toEqual([]);
  expect(
    toRuns(within(screen.getByRole("table", { name: "Versions" })).queryAllByRole("link")),
  ).toEqual([]);
});

test("a bar's segment is a link the keyboard reaches, and its focus shows the day and what a click opens", async () => {
  serve();
  await open();

  const segment = (await screen.findByRole("region", { name: "Runs per day" })).querySelector(
    'a[aria-label="Nov 27, Auto merged: 1 runs"]',
  );
  if (!(segment instanceof HTMLElement)) throw new Error("no segment link");
  segment.focus();
  expect(segment).toHaveFocus();
  fireEvent.focus(segment);
  const tip = region("Runs per day").getByRole("tooltip");
  expect(tip).toHaveTextContent("Nov 27");
  expect(tip).toHaveTextContent("Click: open these runs");
});

test("the stage panel's attempts rows link to their runs, and its Failed runs come last, five of them", async () => {
  const failed = Array.from({ length: 6 }, (_, index) =>
    runRow({ id: `f${String(index)}`, status: "finished", outcome: "failed", current_stage: null }),
  );
  const asked = serve(failed, 7);
  await open();
  const panel = await openStage(/^Implement/);

  const stage = { ...SCOPE, stage: "implement" };
  expect(drillOf(panel.getByRole("link", { name: /^Once/ }))).toEqual({ ...stage, attempts: 1 });
  expect(drillOf(panel.getByRole("link", { name: /^Three times/ }))).toEqual({
    ...stage,
    attempts: 3,
  });
  expect(drillOf(panel.getByRole("link", { name: /^Four or more/ }))).toEqual({
    ...stage,
    min_attempts: 4,
  });
  expect(drillOf(panel.getByRole("link", { name: "1 run ran it more than once" }))).toEqual({
    ...stage,
    min_attempts: 2,
  });
  expect(panel.queryByText("Failed runs", { selector: "dt *, dt" })).toBeNull(); // no longer a total

  const heading = await panel.findByRole("heading", { name: /^Failed runs\s*7$/ });
  const tokens = panel.getByRole("heading", { name: "Tokens" });
  expect(tokens.compareDocumentPosition(heading) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy();
  expect(drillOf(panel.getByRole("link", { name: "View all 7 in Runs" }))).toEqual({
    ...SCOPE,
    failed_stage: "implement",
  });
  const table = within(panel.getByRole("table", { name: "Failed runs" }));
  const rows = table.getAllByRole("row");
  expect(rows[0]?.textContent).toBe("StatusTaskStartedCost");
  expect(rows).toHaveLength(6); // the header and the 5 newest
  expect(within(rows[1] ?? document.body).getByRole("link", { name: "Failed" })).toHaveAttribute(
    "href",
    "/projects/acme/runs/f0",
  );
  const query = asked.at(-1);
  expect(query?.get("failed_stage")).toBe("implement");
  expect(query?.get("version")).toBe("2");
  expect(query?.getAll("workflow_type")).toEqual(["standard"]);
  expect(query?.get("limit")).toBe("6");
});

test("a stage no run failed at has no Failed runs section, and asks for none", async () => {
  const asked = serve();
  await open({ workflow: "standard" });
  const panel = await openStage(/^Review/);

  expect(panel.getByRole("heading", { name: "Tokens" })).toBeInTheDocument();
  expect(panel.queryByRole("heading", { name: /^Failed runs/ })).toBeNull();
  expect(asked).toEqual([]);
});
