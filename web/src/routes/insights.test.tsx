import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { InsightsPage } from "@/routes/insights";
import { renderWithQuery } from "@/test/render";
import { http, server } from "@/test/server";

// Seeded numbers for both views; each test checks the page shows them as the API gave them.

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
    failed_runs: 1,
    tokens: { uncached_input: 1200, cache_read: 50000, cache_write: 8000, output: 3000 },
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
    retries: 2,
    cost_usd: "0",
    cost_per_run_usd: "0",
    machine_seconds: 300,
    machine_seconds_per_run: 100,
    failed_runs: 2,
    tokens: { uncached_input: 0, cache_read: 0, cache_write: 0, output: 0 },
  }),
];

const TOKENS = { uncached_input: 1500, cache_read: 900000, cache_write: 120000, output: 45000 };

const MODELS: Schemas["ModelUsage"][] = [
  {
    harness: "claude-code",
    model: "claude-sonnet-5-5",
    steps: 5,
    tokens: { uncached_input: 1000, cache_read: 800000, cache_write: 100000, output: 40000 },
    cost_usd: "10.40",
    cost_unknown_steps: 0,
  },
  {
    harness: "claude-code",
    model: null,
    steps: 2,
    tokens: { uncached_input: 500, cache_read: 100000, cache_write: 20000, output: 5000 },
    cost_usd: "2.00",
    cost_unknown_steps: 2,
  },
];

const PROJECT: Schemas["ProjectInsights"] = {
  from: "2026-11-27T00:00:00Z",
  to: "2026-11-29T12:00:00Z",
  project: "acme",
  runs: 7,
  days: [
    { day: "2026-11-27", merged_by_fact: 2, merged_after_review: 0, failed: 1, other: 0 },
    { day: "2026-11-28", merged_by_fact: 0, merged_after_review: 1, failed: 2, other: 0 },
    { day: "2026-11-29", merged_by_fact: 0, merged_after_review: 0, failed: 0, other: 1 },
  ],
  merged_days: [
    { day: "2026-11-27", no_person: 2, needed_person: 0 },
    { day: "2026-11-28", no_person: 1, needed_person: 1 },
    { day: "2026-11-29", no_person: 0, needed_person: 0 },
  ],
  cost_days: [
    { day: "2026-11-27", cost_usd: "8.40", cost_unknown_steps: 0 },
    { day: "2026-11-28", cost_usd: "4.00", cost_unknown_steps: 2 },
    { day: "2026-11-29", cost_usd: "0", cost_unknown_steps: 0 },
  ],
  action_days: [
    { day: "2026-11-27", opened: 3, resolved: 1, outstanding: 2 },
    { day: "2026-11-28", opened: 1, resolved: 2, outstanding: 1 },
    { day: "2026-11-29", opened: 2, resolved: 0, outstanding: 3 },
  ],
  tasks_done: 3,
  cost_usd: "12.40",
  cost_unknown_steps: 2,
  cost_per_task_usd: "4.1333",
  needed_person_share: 0.5,
  auto_merged_share: 2 / 3,
  stages: STAGES,
  tokens: TOKENS,
  models: MODELS,
};

const WORKFLOW: Schemas["WorkflowInsights"] = {
  from: "2026-11-27T00:00:00Z",
  to: "2026-11-29T12:00:00Z",
  project: "acme",
  workflow_type: "standard",
  runs: 5,
  days: [{ day: "2026-11-27", merged_by_fact: 1, merged_after_review: 0, failed: 0, other: 4 }],
  merged_days: [{ day: "2026-11-27", no_person: 0, needed_person: 3 }],
  stages: STAGES,
  tokens: TOKENS,
  models: MODELS,
  builds: [
    {
      worker_version: "3f2a9c41d0be+8e1d4b7a20c9",
      fact_version: "0.5.2",
      config_version: "8e1d4b7a20c9", // pragma: allowlist secret (a config version, not a secret)
      home_sha: "c41d0be93f2a", // pragma: allowlist secret (a commit SHA)
      runs: 4,
      finished: 4,
      succeeded: 3,
      success_rate: 0.75,
    },
    { worker_version: null, runs: 1, finished: 0, succeeded: 0, success_rate: null },
  ],
  manifest: [
    { id: "implement", label: "Implement", kind: "agent" },
    { id: "checks", label: "Checks", kind: "shell", loops_to: "implement" },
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

function serve() {
  server.use(
    http.get("/api/v1/projects/{project}/workflows", ({ response }) =>
      response(200).json(WORKFLOWS),
    ),
    http.get("/api/v1/projects/{project}/insights", ({ response }) => response(200).json(PROJECT)),
    http.get("/api/v1/projects/{project}/workflows/{workflow_type}/insights", ({ response }) =>
      response(200).json(WORKFLOW),
    ),
  );
}

function tile(name: string) {
  return within(screen.getByRole("group", { name }));
}

test("the project overview shows the seeded totals, PRs merged, runs, cost and human actions per day", async () => {
  serve();
  renderWithQuery(<InsightsPage project="acme" search={{}} onSearchChange={() => undefined} />);

  expect(await screen.findByRole("group", { name: "Runs" })).toHaveTextContent("7");
  expect(tile("Tasks done").getByText("3")).toBeInTheDocument();
  expect(tile("Total cost").getByText("$12.40+")).toBeInTheDocument();
  expect(tile("Total cost").getByText("2 steps reported no cost")).toBeInTheDocument();
  expect(tile("Avg cost per task").getByText("$4.13")).toBeInTheDocument();
  expect(tile("Needed Human").getByText("50%")).toBeInTheDocument();
  expect(tile("Auto-Merged").getByText("67%")).toBeInTheDocument();

  const merges = screen.getByRole("list", { name: "PRs merged per day legend" });
  expect(
    within(merges)
      .getAllByRole("listitem")
      .map((item) => item.textContent),
  ).toEqual(["No Human Action3", "Human Actions1"]);
  expect(
    screen.getByRole("img", { name: "PRs merged per day: 4 PRs over 3 days" }),
  ).toBeInTheDocument();
  const legend = screen.getByRole("list", { name: "Runs per day legend" });
  expect(
    within(legend)
      .getAllByRole("listitem")
      .map((item) => item.textContent),
  ).toEqual(["Auto-Merged2", "Human Review1", "Other1", "Failed3"]);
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
  ).toEqual(["Daily cost", "7-day average", "Steps reported no cost"]);
  const actions = within(screen.getByLabelText("Human actions per day figures"));
  expect(actions.getAllByRole("definition").map((value) => value.textContent)).toEqual([
    "3",
    "6",
    "3",
  ]);
  expect(actions.getAllByRole("term").map((label) => label.textContent)).toEqual([
    "Waiting on you now",
    "Opened",
    "Resolved",
  ]);
  expect(screen.queryByRole("table", { name: "Stages" })).toBeNull(); // per stage is a workflow's

  const rows = within(
    screen.getByRole("table", { name: "Tokens per harness and model" }),
  ).getAllByRole("row");
  expect(rows.map((row) => row.textContent)).toEqual([
    "Harness / modelStepsUncached inputCache readCache writeOutputTotal known costNo cost reported",
    "claude-code / claude-sonnet-5-551,000800,000100,00040,000$10.40—",
    "claude-code (default model)2500100,00020,0005,000$2.002 steps",
    // the window's tokens; no step's cost is counted as $0
    "Total71,500900,000120,00045,000$12.402 steps",
  ]);
});

test("a workflow's dashboard puts each stage's numbers on the graph and in a sortable table", async () => {
  serve();
  renderWithQuery(
    <InsightsPage
      project="acme"
      search={{ workflow: "standard" }}
      onSearchChange={() => undefined}
    />,
  );

  expect(
    await screen.findByRole("button", {
      name: "Implement, $3.50 · 30m 00s, 6 attempts · 25% failed",
    }),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("button", { name: "Checks, $0.00 · 5m 00s, 5 attempts · 67% failed" }),
  ).toBeInTheDocument();
  expect(screen.getByRole("img", { name: "Checks loops back to Implement" })).toBeInTheDocument();
  // the workflow's own per-day charts
  expect(
    screen.getByRole("img", { name: "PRs merged per day: 3 PRs over 1 days" }),
  ).toBeInTheDocument();
  expect(screen.getByRole("img", { name: "Runs per day: 5 runs over 1 days" })).toBeInTheDocument();

  const stages = screen.getByRole("table", { name: "Stages" });
  const checks = within(stages).getByRole("row", { name: /^Checks/ });
  expect(checks).toHaveTextContent(
    /^Checks\s*3\s*5\s*2\s*\$0\.00\s*\$0\.00\s*5m 00s\s*1m 40s\s*0\s*0\s*0\s*0\s*2 \(67%\)$/,
  );
  const names = () =>
    within(stages)
      .getAllByRole("row")
      .slice(1)
      .map((row) => row.firstChild?.textContent);
  fireEvent.click(within(stages).getByRole("button", { name: "Total machine time" }));
  expect(names()).toEqual(["Checks", "Implement"]); // ascending
  fireEvent.click(within(stages).getByRole("button", { name: "Total machine time" }));
  expect(names()).toEqual(["Implement", "Checks"]); // descending
  // each stage's tokens, beside its cost and time
  expect(within(stages).getByRole("row", { name: /^Implement/ })).toHaveTextContent(
    /7m 30s\s*1,200\s*50,000\s*8,000\s*3,000/,
  );
  expect(screen.getByRole("table", { name: "Tokens per harness and model" })).toBeInTheDocument();
});

test("each version shows its fact version and its hashes shortened", async () => {
  serve();
  renderWithQuery(
    <InsightsPage
      project="acme"
      search={{ workflow: "standard" }}
      onSearchChange={() => undefined}
    />,
  );

  const versions = within(await screen.findByRole("table", { name: "Versions" })).getAllByRole(
    "row",
  );
  expect(versions[1]).toHaveTextContent(/^0\.5\.2\s*3f2a9c4\s*8e1d4b7\s*c41d0be\s*4\s*4\s*75%$/);
  expect(versions[2]).toHaveTextContent(/^Not recorded\s*—\s*—\s*1\s*0\s*—$/);
});

test("the graph and the stage table point at and pick the same stage", async () => {
  serve();
  renderWithQuery(
    <InsightsPage
      project="acme"
      search={{ workflow: "standard" }}
      onSearchChange={() => undefined}
    />,
  );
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
  fireEvent.click(row); // a second click lets it go
  expect(node).toHaveAttribute("aria-pressed", "false");
  expect(row).toHaveAttribute("aria-selected", "false");

  fireEvent.keyDown(row, { key: "Enter" });
  expect(node).toHaveAttribute("aria-pressed", "true");
  fireEvent.keyDown(document, { key: "Escape" });
  expect(row).toHaveAttribute("aria-selected", "false");
});

test("choosing a range or a dashboard changes the search", async () => {
  serve();
  const changes: unknown[] = [];
  renderWithQuery(
    <InsightsPage
      project="acme"
      search={{}}
      onSearchChange={(search) => {
        changes.push(search);
      }}
    />,
  );
  await screen.findByRole("group", { name: "Runs" });

  fireEvent.click(screen.getByRole("button", { name: "7 days" }));
  fireEvent.click(await screen.findByRole("button", { name: "Workflow standard" }));

  expect(changes).toEqual([
    { range: "7d", workflow: undefined },
    { range: undefined, workflow: "standard" },
  ]);
});
