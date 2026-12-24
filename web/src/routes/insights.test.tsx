import { focusManager } from "@tanstack/react-query";
import { fireEvent, screen, within } from "@testing-library/react";
import { HttpResponse } from "msw";
import { afterEach, expect, test, vi } from "vitest";

import { InsightsPage } from "@/routes/insights";
import { renderWithRouter } from "@/test/render";
import { PROJECT, WORKFLOWS } from "@/test/project-insights";
import { http, server } from "@/test/server";

// The project overview's seeded numbers (`test/project-insights.ts`); the test checks the page shows them as the API gave them (a workflow's
// dashboard is tested in `components/insights/workflow-insights.test.tsx`).

function serve() {
  server.use(
    http.get("/api/v1/projects/{project}/workflows", ({ response }) =>
      response(200).json(WORKFLOWS),
    ),
    http.get("/api/v1/projects/{project}/insights", ({ response }) => response(200).json(PROJECT)),
  );
}

function tile(name: string) {
  return within(screen.getByRole("group", { name }));
}

test("the project overview shows the seeded totals, PRs merged, runs, cost and human actions per day", async () => {
  serve();
  renderWithRouter(<InsightsPage project="acme" search={{}} onSearchChange={() => undefined} />);

  expect(await screen.findByRole("group", { name: "Runs" })).toHaveTextContent("7");
  expect(tile("Tasks done").getByText("3")).toBeInTheDocument();
  expect(tile("Total cost").getByText("$12.40+")).toBeInTheDocument();
  expect(tile("Total cost").getByText("2 steps reported no cost")).toBeInTheDocument();
  expect(tile("Average cost per task").getByText("$4.13")).toBeInTheDocument();
  expect(tile("Needed a human").getByText("50%")).toBeInTheDocument();
  expect(tile("Auto merged").getByText("67%")).toBeInTheDocument();

  const merges = screen.getByRole("list", { name: "Change sets merged per day legend" });
  expect(
    within(merges)
      .getAllByRole("listitem")
      .map((item) => item.textContent),
  ).toEqual(["No human action3", "Human action1"]);
  expect(
    screen.getByRole("img", { name: "Change sets merged per day: 4 change sets over 3 days" }),
  ).toBeInTheDocument();
  const legend = screen.getByRole("list", { name: "Runs per day legend" });
  expect(
    within(legend)
      .getAllByRole("listitem")
      .map((item) => item.textContent),
  ).toEqual(["Auto merged2", "Human review1", "Other1", "Failed3"]);
  expect(screen.getByRole("img", { name: "Runs per day: 7 runs over 3 days" })).toBeInTheDocument();
  // an unknown cost is never 0: the total says so, and the legend names the rings marking those days
  const cost = within(screen.getByLabelText("Cost per day figures"));
  expect(cost.getAllByRole("definition").map((value) => value.textContent)).toEqual([
    "$12.40+2 steps reported no cost",
    "$4.13", // the average over the 3 days
    "$8.40",
  ]);
  expect(cost.getAllByRole("term").map((label) => label.textContent)).toEqual([
    "Over 3 days",
    "Average per day",
    "Peak, Nov 27",
  ]);
  expect(
    within(screen.getByRole("list", { name: "Cost per day legend" }))
      .getAllByRole("listitem")
      .map((item) => item.textContent),
  ).toEqual(["Daily cost", "7-day average", "No cost reported"]);
  const actions = within(screen.getByLabelText("Human actions per day figures"));
  expect(actions.getAllByRole("definition").map((value) => value.textContent)).toEqual([
    "3",
    "6",
    "3",
  ]);
  expect(actions.getAllByRole("term").map((label) => label.textContent)).toEqual([
    "Waiting for you now",
    "Opened",
    "Resolved",
  ]);
  expect(screen.queryByRole("table", { name: "Stages" })).toBeNull(); // per stage is a workflow's

  const rows = within(
    screen.getByRole("table", { name: "Tokens per harness and model" }),
  ).getAllByRole("row");
  expect(rows.map((row) => row.textContent)).toEqual([
    "Harness / modelStepsUncached inputCache readCache writeOutputTotal known costNo cost reported",
    "claude-code / claude-sonnet-5-551K800K100K40K$10.40—",
    "claude-code (default model)2500100K20K5K$2.002 steps",
    // the window's tokens; no step's cost is counted as $0
    "Total71.5K900K120K45K$12.402 steps",
  ]);
});

afterEach(() => {
  focusManager.setFocused(undefined);
  vi.useRealTimers();
});

/** Hover day `index` of the chart drawn as the image named `name`; returns its tooltip's text. */
function hover(name: RegExp, index: number): string | null {
  const image = screen.getByRole("img", { name });
  const column = image.querySelectorAll('rect[fill="transparent"]')[index];
  const section = image.closest("section");
  if (!column || !section) throw new Error(`no column ${String(index)}`);
  fireEvent.mouseEnter(column);
  return within(section).getByRole("tooltip").textContent;
}

test("each day's tooltip says how many runs or change sets it counts, and the current UTC day reads so far", async () => {
  vi.useFakeTimers({ toFake: ["Date"] });
  vi.setSystemTime(new Date("2026-11-29T08:00:00Z"));
  serve();
  renderWithRouter(<InsightsPage project="acme" search={{}} onSearchChange={() => undefined} />);
  await screen.findByRole("group", { name: "Runs" });

  // a row without a swatch is a total, in the chart's unit
  expect(hover(/^Change sets merged per day:/, 0)).toMatch(
    /^Nov 27No human action2Human action0Total2 change sets/,
  );
  expect(hover(/^Runs per day:/, 1)).toMatch(
    /^Nov 28Auto merged0Human review1Other0Failed2Total3 runs/,
  );
  expect(hover(/^Runs per day:/, 2)).toMatch(/^Nov 29, so farAuto merged0.*Total1 run(?!s)/);
  expect(hover(/^Cost per day:/, 1)).toMatch(/^Nov 28Cost\$4\.00.*Runs2No cost reported2 steps/);
  expect(hover(/^Cost per day:/, 2)).toMatch(/^Nov 29, so farCost\$0\.00.*Runs0/);
});

test("coming back to the browser tab does not load the numbers again", async () => {
  serve();
  const { client } = renderWithRouter(
    <InsightsPage project="acme" search={{}} onSearchChange={() => undefined} />,
  );
  await screen.findByRole("group", { name: "Runs" });
  const loads = (...queryKey: string[]) =>
    client
      .getQueryCache()
      .findAll({ queryKey })
      .map(({ state }) => [state.dataUpdateCount, state.fetchStatus]);
  await expect.poll(() => loads("projects", "acme", "workflows")).toEqual([[1, "idle"]]);

  focusManager.setFocused(false);
  focusManager.setFocused(true);

  await expect.poll(() => loads("projects", "acme", "workflows")).toEqual([[2, "idle"]]); // the focus was seen
  expect(loads("insights")).toEqual([[1, "idle"]]);
});

test("the range switch changes the search", async () => {
  serve();
  const changes: unknown[] = [];
  renderWithRouter(
    <InsightsPage
      project="acme"
      search={{}}
      onSearchChange={(search) => {
        changes.push(search);
      }}
    />,
  );
  fireEvent.click(
    within(await screen.findByRole("group", { name: "Time range" })).getByRole("button", {
      name: "7 days",
    }),
  );

  expect(changes).toEqual([{ range: "7d" }]);
});

test("the sidebar picks the dashboard: a workflow sets ?workflow=, Overview clears it and the version", async () => {
  serve();
  server.use(
    http.get(
      "/api/v1/projects/{project}/workflows/{workflow_type}/insights",
      () => new HttpResponse(null, { status: 404 }),
    ),
  );
  renderWithRouter(
    <InsightsPage
      project="acme"
      search={{ range: "7d", workflow: "retired", version: 2 }}
      onSearchChange={() => undefined}
    />,
  );
  const nav = within(await screen.findByRole("navigation", { name: "Insights" }));
  const workflows = within(nav.getByRole("group", { name: "Workflows" }));
  // a workflow named in the URL but no longer defined keeps its item, current while a version is picked
  expect(await workflows.findByRole("link", { name: "standard" })).toHaveAttribute(
    "href",
    "/projects/acme/insights?range=7d&workflow=standard",
  );
  expect(workflows.getByRole("link", { name: "retired" })).toHaveAttribute("aria-current", "page");
  expect(nav.getByRole("link", { name: "Overview" })).toHaveAttribute(
    "href",
    "/projects/acme/insights?range=7d",
  );
  expect(nav.getByRole("link", { name: "Overview" })).not.toHaveAttribute("aria-current");
});
