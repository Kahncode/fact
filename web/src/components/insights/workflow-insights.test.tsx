import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import type { Schemas } from "@/api/client";
import { InsightsPage } from "@/routes/insights";
import type { InsightsSearch } from "@/lib/insights";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// A workflow's dashboard against seeded numbers: two versions in the window, v2 adding Checks and removing Review.

const spread = (median: number) => ({ median, p25: median / 2, p75: median * 2 });
const DAYS = ["2026-11-27", "2026-11-28", "2026-11-29"];

function stage(fields: Partial<Schemas["StageInsight"]>): Schemas["StageInsight"] {
  return {
    stage_id: "implement",
    label: "Implement",
    runs: 4,
    attempts: 6,
    retries: 2,
    cost_usd: "3.50",
    cost_unknown_steps: 0,
    cost_per_run_usd: "0.875",
    machine_seconds: 1800,
    machine_seconds_per_run: 450,
    previous_machine_seconds_per_run: 600,
    failed_runs: 1,
    first_version: 1,
    tokens: { uncached_input: 1200, cache_read: 50000, cache_write: 8000, output: 3000 },
    attempt_runs: { once: 3, twice: 0, three_times: 1, four_or_more: 0 },
    days: DAYS.map((day, index) => ({ day, seconds: index === 1 ? null : spread(400) })),
    ...fields,
  };
}

const STAGES = [
  stage({}),
  stage({
    stage_id: "checks",
    label: "Checks",
    runs: 3,
    attempts: 5,
    cost_usd: "0",
    cost_per_run_usd: "0",
    machine_seconds: 300,
    machine_seconds_per_run: 100,
    previous_machine_seconds_per_run: null,
    failed_runs: 2,
    first_version: 2,
  }),
  stage({ stage_id: "review", label: "Review", runs: 1, attempts: 1, failed_runs: 0 }),
];

const VERSIONS: Schemas["VersionInsight"][] = [
  {
    number: 2,
    current: true,
    first_run_at: "2026-11-28T09:00:00Z",
    last_run_at: "2026-11-29T09:00:00Z",
    added: [{ id: "checks", label: "Checks" }],
    removed: [{ id: "review", label: "Review" }],
    runs: 4,
    success_rate: 0.75,
    median_total_seconds: 3600,
    attempts_per_stage: 1.5,
  },
  {
    number: 1,
    current: false,
    first_run_at: "2026-10-01T09:00:00Z",
    last_run_at: "2026-11-27T09:00:00Z",
    added: [],
    removed: [],
    runs: 1,
    success_rate: null,
    median_total_seconds: null,
    attempts_per_stage: 1,
  },
];

const WORKFLOW: Schemas["WorkflowInsights"] = {
  from: "2026-11-27T00:00:00Z",
  to: "2026-11-29T12:00:00Z",
  project: "acme",
  workflow_type: "standard",
  runs: 5,
  days: DAYS.map((day) => ({
    day,
    merged_by_fact: 1,
    merged_after_review: 0,
    failed: 0,
    other: 1,
  })),
  merged_days: DAYS.map((day) => ({ day, no_person: 1, needed_person: 0 })),
  stages: STAGES,
  tokens: { uncached_input: 1200, cache_read: 50000, cache_write: 8000, output: 3000 },
  models: [],
  headline: {
    runs: 5,
    success_rate: 0.8,
    median_total_seconds: 3600,
    median_machine_seconds: 900,
    cost_per_run_usd: "2.48",
    cost_unknown_runs: 1,
    attempts_per_stage: 1.5,
    previous: {
      runs: 4,
      success_rate: 0.5,
      median_total_seconds: 4800,
      median_machine_seconds: 900,
      cost_per_run_usd: "2.00",
      cost_unknown_runs: 0,
      attempts_per_stage: 1,
    },
  },
  time_days: DAYS.map((day, index) => ({
    day,
    runs: index === 1 ? 0 : 2,
    total_seconds: index === 1 ? null : spread(3600),
    machine_seconds: index === 1 ? null : spread(900),
    waiting_seconds: index === 1 ? null : spread(1200),
  })),
  versions: VERSIONS,
  manifest: [
    { id: "implement", label: "Implement", executor: "agent" },
    { id: "checks", label: "Checks", executor: "shell", loops_to: "implement" },
  ],
};

const WORKFLOWS: Schemas["ProjectWorkflows"] = {
  error: null,
  workflows: [
    {
      name: "standard",
      path: ".fact/workflows/standard.yaml",
      types: [],
      complexities: [],
      stages: [],
      change_sets: [],
    },
  ],
};

/** Serves the dashboard and records the version each request asked for. */
function serve(): (string | null)[] {
  const asked: (string | null)[] = [];
  server.use(
    http.get("/api/v1/projects/{project}/workflows", ({ response }) =>
      response(200).json(WORKFLOWS),
    ),
    http.get(
      "/api/v1/projects/{project}/workflows/{workflow_type}/insights",
      ({ request, response }) => {
        asked.push(new URL(request.url).searchParams.get("version"));
        return response(200).json(WORKFLOW);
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
    screen.getByRole("heading", { name: "PRs merged per day" }),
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

test("the stage graph and its seven columns show time and attempts per run, new and older stages apart", async () => {
  serve();
  open();

  expect(
    await screen.findByRole("button", { name: "Implement, 7m 30s per run, 1.5 attempts per run" }),
  ).toBeInTheDocument();
  const stages = screen.getByRole("table", { name: "Stages" });
  const rows = within(stages).getAllByRole("row");
  expect(rows[0]?.textContent).toBe(
    "StageRunsAttempts per runAverage time per runTime day by dayAverage cost per runFailed here",
  );
  expect(rows[1]).toHaveTextContent(
    /^Implement\s*4 \(80%\)\s*1\.5\s*7m 30s\s*-25%\s*\$0\.88\s*1 \(25%\)$/,
  );
  expect(rows[2]).toHaveTextContent(
    /^Checksnew in v2\s*3 \(60%\)\s*1\.7\s*1m 40s\s*—\s*\$0\.00\s*2 \(67%\)$/,
  );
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
  expect(within(panel).getByText("1 run ran it more than once")).toBeInTheDocument();
  const totals = within(within(panel).getByLabelText("Totals", { selector: "dl" }));
  expect(totals.getAllByRole("definition").map((value) => value.textContent)).toEqual([
    "$3.50",
    "30m 00s",
    "6 (2 repeats)",
    "1",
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
