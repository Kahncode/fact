import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import type { Schemas } from "@/api/client";
import { InsightsPage } from "@/routes/insights";
import type { InsightsSearch } from "@/lib/insights";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";
import { WORKFLOW, WORKFLOWS, stage as seededStage } from "@/test/workflow-insights";

// A workflow's dashboard against seeded numbers (`test/workflow-insights.ts`).

/** Serves the dashboard and records the version each request asked for; the Runs list has no run. */
function serve(insights: Schemas["WorkflowInsights"] = WORKFLOW): (string | null)[] {
  const asked: (string | null)[] = [];
  server.use(
    http.get("/api/v1/projects/{project}/runs", ({ response }) =>
      response(200).json([], { headers: { "X-Total-Count": "0" } }),
    ),
    http.get("/api/v1/projects/{project}/workflows", ({ response }) =>
      response(200).json(WORKFLOWS),
    ),
    http.get(
      "/api/v1/projects/{project}/workflows/{workflow_type}/insights",
      ({ request, response }) => {
        asked.push(new URL(request.url).searchParams.get("version"));
        return response(200).json(insights);
      },
    ),
  );
  return asked;
}

function open(search: InsightsSearch = { workflow: "standard" }) {
  const changes: InsightsSearch[] = [];
  renderWithRouter(
    <InsightsPage
      project="acme"
      search={search}
      onSearchChange={(next) => {
        changes.push(next);
      }}
    />,
  );
  return changes;
}

test("the dashboard shows, in order, the version bar, the numbers, the charts, the stages and the versions", async () => {
  serve();
  open();
  const runs = await screen.findByRole("group", { name: "Runs" });

  const order = [
    screen.getByRole("region", { name: "Workflow version" }),
    runs,
    screen.getByRole("heading", { name: "How long a run takes" }),
    screen.getByRole("heading", { name: "What a run costs" }),
    screen.getByRole("heading", { name: "Change sets merged per day" }),
    screen.getByRole("heading", { name: "Runs per day" }),
    screen.getByRole("region", { name: "Workflow graph" }),
    screen.getByRole("table", { name: "Stages" }),
    screen.getByRole("table", { name: "Versions" }),
  ];
  const all = [...document.body.querySelectorAll("*")];
  const positions = order.map((element) => all.indexOf(element));
  expect(positions).toEqual([...positions].sort((a, b) => a - b));
  expect(runs).toHaveTextContent("5+1 vs previous 30 days");
  expect(screen.getByRole("group", { name: "Succeeded" })).toHaveTextContent("80%+30 pts");
  expect(screen.getByRole("group", { name: "Median total time" })).toHaveTextContent("-25%");
  expect(screen.getByRole("group", { name: "Average cost per run" })).toHaveTextContent(
    "$2.48++24% vs previous 30 days1 run with unknown cost",
  );
  expect(document.body).not.toHaveTextContent(/wall time|human wait/i);
});

test("the stage graph and its six columns show time, cost and attempts per run, new and older stages apart", async () => {
  serve();
  open();

  expect(
    await screen.findByRole("button", { name: "Implement, 7m 30s per run, 1.5 attempts per run" }),
  ).toBeInTheDocument();
  const stages = screen.getByRole("table", { name: "Stages" });
  const rows = within(stages).getAllByRole("row");
  expect(rows[0]?.textContent).toBe("StageRunsAttempts per runTime per runCost per runFailed here");
  expect(rows[1]).toHaveTextContent(
    /^Implement\s*4 \(80%\)\s*1\.5\s*7m 30s\s*-25%\s*\$0\.88\s*\+25%\s*1 \(25%\)$/,
  );
  expect(rows[2]).toHaveTextContent(
    /^Checksnew in v2\s*3 \(60%\)\s*1\.7\s*1m 40s\s*—\s*\$0\.00\s*—\s*2 \(67%\)$/,
  );
  // the attempts bar is the only bar left: one per row
  expect(within(stages).getAllByRole("group", { name: "Runs by attempts" })).toHaveLength(2);
  expect(within(stages).queryByText("Review")).toBeNull();
  // the stage only v1 had is listed apart, without a node
  expect(
    within(screen.getByRole("table", { name: "Not in the current version" })).getByText("Review"),
  ).toBeInTheDocument();
  expect(screen.queryByRole("button", { name: /^Review, / })).toBeNull();
});

test("the run time chart switches between its three views and marks where v2 first ran", async () => {
  serve();
  const changes = open();
  const scroll = vi.spyOn(window, "scrollTo");

  const chart = await screen.findByRole("img", { name: /^How long a run takes:/ });
  expect(chart).toHaveAccessibleName(
    "How long a run takes: the median per day over 3 days, 1 without a run",
  );
  const views = screen.getByRole("group", { name: "Run time" });
  expect(
    within(views)
      .getAllByRole("button")
      .map((button) => button.textContent),
  ).toEqual(["Total time", "Machine time", "Waiting for you"]);
  fireEvent.click(within(views).getByRole("button", { name: "Waiting for you" }));
  expect(within(views).getByRole("button", { name: "Waiting for you" })).toHaveAttribute(
    "aria-pressed",
    "true",
  );

  // v1 first ran before the window: only v2 has a line
  expect(
    within(screen.getByRole("region", { name: "How long a run takes" })).queryByRole("button", {
      name: "Pick v1",
    }),
  ).toBeNull();
  fireEvent.click(
    within(screen.getByRole("region", { name: "How long a run takes" })).getByRole("button", {
      name: "Pick v2",
    }),
  );
  expect(changes).toEqual([{ workflow: "standard", version: 2 }]);
  expect(scroll).toHaveBeenCalledWith({ top: 0, behavior: "smooth" });

  // What a run costs: drawn the same way, its version line picks too, and Nov 29's unknown cost is ringed
  const cost = within(screen.getByRole("region", { name: "What a run costs" }));
  fireEvent.click(cost.getByRole("button", { name: "Pick v2" }));
  expect(changes).toEqual([
    { workflow: "standard", version: 2 },
    { workflow: "standard", version: 2 },
  ]);
  expect(
    within(cost.getByRole("list", { name: "What a run costs legend" }))
      .getAllByRole("listitem")
      .map((item) => item.textContent),
  ).toEqual(["Median", "Half of the runs (25th to 75th percentile)", "No cost reported"]);
  // its Runs row counts only the finished runs of known cost, the one of unknown cost apart
  const nov29 = screen
    .getByRole("img", { name: /^What a run costs:/ })
    .querySelectorAll('rect[fill="transparent"]')[2];
  if (!nov29) throw new Error("no column for Nov 29");
  fireEvent.mouseEnter(nov29);
  expect(screen.getByRole("tooltip")).toHaveTextContent(/Runs1No cost reported1 run/);
  scroll.mockRestore();
});

test("picking a stage opens its panel, and Escape, its close button or a second click closes it", async () => {
  serve();
  open();
  const row = within(await screen.findByRole("table", { name: "Stages" })).getByRole("row", {
    name: /^Implement/,
  });

  fireEvent.click(row);
  const panel = screen.getByRole("complementary", { name: "Stage Implement" });
  expect(
    within(panel).getByRole("heading", { name: "Time per run, day by day" }),
  ).toBeInTheDocument();
  expect(
    within(panel).getByRole("img", { name: /^Cost per run, day by day:/ }),
  ).toBeInTheDocument();
  expect(within(panel).getByText("1 run ran it more than once")).toBeInTheDocument();
  const totals = within(within(panel).getByLabelText("Totals", { selector: "dl" }));
  // the share is of every stage the response holds: $3.50 of $7.00, 30m of 65m
  expect(totals.getAllByRole("definition").map((value) => value.textContent)).toEqual([
    "$3.50",
    "$0.88 per run",
    "30m 00s",
    "7m 30s per run",
    "6",
    "2 repeats",
    "50%",
    "46% of the machine time",
  ]);
  const tokens = within(within(panel).getByLabelText("Tokens", { selector: "dl" }));
  expect(tokens.getAllByRole("definition").map((value) => value.textContent)).toEqual([
    "1.2K",
    "50K",
    "8K",
    "3K",
  ]);
  // the exact value is one focus away
  const exact = tokens.getByText("1.2K");
  fireEvent.focus(exact);
  expect(await screen.findByRole("tooltip")).toHaveTextContent("1,200");
  fireEvent.blur(exact);

  fireEvent.keyDown(document, { key: "Escape" });
  expect(row).toHaveAttribute("aria-selected", "false");
  fireEvent.click(row);
  fireEvent.click(screen.getByRole("button", { name: "Close the stage panel" }));
  expect(row).toHaveAttribute("aria-selected", "false");
  fireEvent.click(row);
  fireEvent.click(row);
  expect(row).toHaveAttribute("aria-selected", "false");
});

test("a picked version asks for its numbers, fills the bar and goes back to every version", async () => {
  const asked = serve();
  const changes = open({ workflow: "standard", version: 2 });

  const bar = await screen.findByRole("region", { name: "Workflow version" });
  expect(bar).toHaveTextContent("Nov 28 – Nov 294 runsAdded Checks · Removed Review");
  expect(asked).toEqual(["2"]);
  expect(screen.getByRole("group", { name: "Runs" })).toHaveTextContent("vs v1");
  // the graph and the table are the version's alone: no stage is new, none listed apart
  expect(screen.queryByText("new in v2")).toBeNull();
  expect(screen.queryByRole("table", { name: "Not in the current version" })).toBeNull();
  const v2 = within(screen.getByRole("table", { name: "Versions" })).getByRole("row", {
    name: /^v2/,
  });
  expect(v2).toHaveAttribute("aria-selected", "true");
  expect(v2).toHaveTextContent("Added ChecksRemoved Review475%1h 00m1.5");

  const scroll = vi.spyOn(window, "scrollTo");
  fireEvent.click(within(bar).getByRole("button", { name: "Show every version" }));
  fireEvent.change(within(bar).getByRole("combobox"), { target: { value: "1" } });
  expect(scroll).not.toHaveBeenCalled(); // the bar is already in view
  fireEvent.click(
    within(screen.getByRole("table", { name: "Versions" })).getByRole("row", { name: /^v1/ }),
  );
  expect(scroll).toHaveBeenCalledWith({ top: 0, behavior: "smooth" });
  expect(changes.map((change) => change.version)).toEqual([undefined, 1, 1]);
  scroll.mockRestore();
});

test("the graph and the stage table point at and pick the same stage, and a node click opens its panel", async () => {
  serve();
  open();
  const node = await screen.findByRole("button", { name: /^Checks, / });
  const row = within(screen.getByRole("table", { name: "Stages" })).getByRole("row", {
    name: /^Checks/,
  });

  fireEvent.focus(row); // focus counts as pointing at it
  expect(node.className).toContain("ring-sage/60");
  fireEvent.blur(row);
  expect(node.className).not.toContain("ring-sage");

  fireEvent.click(node);
  expect(node).toHaveAttribute("aria-pressed", "true");
  expect(row).toHaveAttribute("aria-selected", "true");
  expect(screen.getByRole("complementary", { name: "Stage Checks" })).toBeInTheDocument();
  fireEvent.click(row); // a second click lets it go
  expect(node).toHaveAttribute("aria-pressed", "false");
  expect(row).toHaveAttribute("aria-selected", "false");
  // it closes after its closing animation
  await waitFor(() => {
    expect(screen.queryByRole("complementary", { name: "Stage Checks" })).toBeNull();
  });

  fireEvent.keyDown(row, { key: "Enter" });
  expect(node).toHaveAttribute("aria-pressed", "true");
  fireEvent.keyDown(document, { key: "Escape" });
  expect(row).toHaveAttribute("aria-selected", "false");
});

test("a segment of the attempts bar and a day of each sparkline say what they show on focus", async () => {
  serve();
  open();
  const row = within(await screen.findByRole("table", { name: "Stages" })).getByRole("row", {
    name: /^Implement/,
  });

  const segment = within(row).getByRole("img", { name: "Three times: 1 run (25%)" });
  fireEvent.focus(segment);
  expect(await screen.findByRole("tooltip")).toHaveTextContent("Three times: 1 run (25%)");
  fireEvent.blur(segment);

  // focused, a sparkline shows its last day with a median; the arrow keys move between days
  const time = within(row).getByRole("img", { name: /^Time per run, day by day/ });
  fireEvent.focus(time);
  expect(await screen.findByRole("tooltip")).toHaveTextContent("Nov 29Median 6m 40s2 runs");
  fireEvent.keyDown(time, { key: "ArrowLeft" });
  expect(screen.getByRole("tooltip")).toHaveTextContent("Nov 28No run reached the stage");
  fireEvent.blur(time);

  const cost = within(row).getByRole("img", { name: /^Cost per run, day by day/ });
  fireEvent.focus(cost);
  expect(await screen.findByRole("tooltip")).toHaveTextContent(
    "Nov 29Median $0.502 runs, 1 of unknown cost",
  );
});

test.each([
  [undefined, "Checks", "No run reached this stage in the previous 30 days"],
  [2, "Checks", "No run of v1 reached this stage"],
  [1, "Checks", "No version before v1"],
])(
  "with version %s, a change with nothing to compare against says why",
  async (version, stage, why) => {
    serve();
    open({ workflow: "standard", ...(version === undefined ? {} : { version }) });
    const row = within(await screen.findByRole("table", { name: "Stages" })).getByRole("row", {
      name: new RegExp(`^${stage}`),
    });
    const dash = within(row).getAllByLabelText(`No change: ${why}`)[0];
    if (!dash) throw new Error("no missing change");
    fireEvent.focus(dash);
    expect(await screen.findByRole("tooltip")).toHaveTextContent(why);
  },
);

test("a change from a previous value of 0 says it was 0, not that no run reached the stage", async () => {
  // the stage's steps all failed before (no machine time counted) and none reported a cost
  serve({
    ...WORKFLOW,
    stages: [seededStage({ previous_machine_seconds_per_run: 0, previous_cost_per_run_usd: "0" })],
  });
  open();
  const row = within(await screen.findByRole("table", { name: "Stages" })).getByRole("row", {
    name: /^Implement/,
  });
  expect(within(row).queryByLabelText(/No run reached this stage/)).toBeNull();
  const time = within(row).getByLabelText("No change: 0s per run before: no change to take from 0");
  fireEvent.focus(time);
  expect(await screen.findByRole("tooltip")).toHaveTextContent("0s per run before");
  fireEvent.blur(time);
  expect(
    within(row).getByLabelText("No change: $0.00 per run before: no change to take from 0"),
  ).toBeInTheDocument();
});
