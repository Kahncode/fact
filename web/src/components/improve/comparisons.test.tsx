import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { BenchmarksView } from "@/components/improve/benchmarks-view";
import { ComparisonView } from "@/components/improve/comparison-page";
import {
  COMPARISON,
  LEFT_OUT,
  POOLS_COMPARISON,
  result,
  RESULTS,
  serveComparison,
} from "@/components/improve/comparisons.fixtures";
import { ComparisonsView } from "@/components/improve/comparisons-view";
import { PROJECT, serveImprove, TASKS } from "@/components/improve/improve.fixtures";
import { openMore } from "@/test/more-actions";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// The Comparisons view and a comparison's page (docs/spec/benchmarks.md, Comparisons).

const table = async (name: string) => within(await screen.findByRole("table", { name }));

test("the list has every comparison, and only one that goes can be stopped", async () => {
  serveImprove();
  renderWithRouter(<ComparisonsView project={PROJECT} />);

  const [running, ended] = (await table("Comparisons"))
    .getAllByRole("row")
    .slice(1)
    .map((row) => within(row));

  expect(running?.getByText("1 of 6")).toBeInTheDocument();
  expect(running?.getByRole("button", { name: "Stop comparison" })).toBeEnabled();
  expect(ended?.getByRole("link", { name: "short_plan" })).toHaveAttribute(
    "href",
    `/projects/${PROJECT}/improve/comparisons/1`,
  );
  expect(ended?.queryByRole("button")).toBeNull();
});

test("a result says what changed, and what the runs do not tell from chance", async () => {
  serveComparison();
  renderWithRouter(<ComparisonView project={PROJECT} id={1} />);

  const [base, tool] = (await table("Result")).getAllByRole("row").slice(1);
  expect(base).toHaveTextContent("6 of 6");
  expect(tool).toHaveTextContent("5 of 6");
  expect(tool).toHaveTextContent("$1.38−35%");
  expect(tool).toHaveTextContent("no clear change");
  expect(tool).toHaveTextContent("0.66−0.14"); // a score's change is a difference
  expect((await table("By task")).getByText(`Left out: ${LEFT_OUT}`)).toBeInTheDocument();
  const runs = (await table("Runs")).getAllByRole("row").slice(1);
  expect(runs[0]).toHaveTextContent("Counts in no result");
  expect(runs[2]).toHaveTextContent("Done before this comparison");
});

test("a variant none of whose runs succeeded shows no cost, time or score", async () => {
  const results = [result("tool", { succeeded: 0 }), ...RESULTS.slice(1)];
  serveComparison({ ...COMPARISON, results });
  renderWithRouter(<ComparisonView project={PROJECT} id={1} />);

  const tool = (await table("Result")).getAllByRole("row").at(-1);
  if (!tool) throw new Error("no row");
  const cells = within(tool).getAllByRole("cell");
  expect(cells.map((cell) => cell.textContent)).toEqual(["tool", "0 of 6", "—", "—", "—"]);
});

test("setups of one pool that ran on different machines warn that the times may show them", async () => {
  const machines = [
    { setup: "default", machine: "studio-1" },
    { setup: "tool", machine: "studio-2" },
  ];
  serveComparison({ ...COMPARISON, machines });
  renderWithRouter(<ComparisonView project={PROJECT} id={1} />);

  expect(await screen.findByRole("region", { name: "Result" })).toHaveTextContent(
    "most runs of default were on studio-1, most of tool on studio-2.",
  );
});

test.each([
  ["run_more" as const, ["Run more"]],
  [null, []],
])("a comparison of pools alone whose report says %s offers %o", async (next_step, steps) => {
  const report = {
    next_step,
    best_setup: "default on cloud",
    summary: "cloud is slower.",
    run_id: "analysis1",
    recorded_at: "2026-12-10T19:00:00Z",
    ranking: [{ setup: "default on cloud", reason: "Cheaper." }],
    report: "Twelve runs.",
  };
  serveComparison({ ...POOLS_COMPARISON, report }, ["studio", "cloud"]);
  renderWithRouter(<ComparisonView project={PROJECT} id={1} />);

  const title = "default on cloud against default on studio";
  expect(await screen.findByRole("heading", { level: 1, name: title })).toBeInTheDocument();
  expect(screen.getByText("Comparison of runner pools")).toBeInTheDocument();
  expect(screen.getByRole("link", { name: "Runner pools" })).toBeInTheDocument();
  const [reference] = (await table("Result")).getAllByRole("row").slice(1);
  expect(reference).toHaveTextContent("default on studio");
  const shown = within(screen.getByRole("region", { name: "Report" }));
  expect(shown.queryAllByText("Next step")).toHaveLength(steps.length);
  const buttons = shown.queryAllByRole("button", { name: /^(Ship|Try|Run more|Drop)/ });
  expect(buttons.map((each) => each.textContent)).toEqual(steps);
});

test.each([
  ["a project with several pools names the one all its setups share", ["default", "cloud"], 1],
  ["a project with one pool names none", ["default"], 0],
])("%s", async (_, pools, shown) => {
  serveComparison(COMPARISON, pools);
  renderWithRouter(<ComparisonView project={PROJECT} id={1} />);

  await screen.findByRole("heading", { level: 1, name: "tool against default" });
  await expect
    .poll(() => screen.queryAllByText((_text, node) => node?.textContent === "On default").length)
    .toBe(shown);
});

test("Stop comparison asks first, then the page shows it stopped with the runs that ended", async () => {
  const going = {
    ...COMPARISON,
    state: "running" as const,
    runs_ended: 7,
    ended_at: null,
    results: [result("tool", { ended: 3, running: 1 }), result("default", { ended: 4 })],
  };
  serveComparison(going);
  let stops = 0;
  server.use(
    http.post("/api/v1/projects/{project}/comparisons/{comparison_id}/stop", ({ response }) => {
      stops += 1;
      const stopped = { ...going, state: "stopped" as const };
      serveComparison(stopped);
      return response(200).json(stopped);
    }),
  );
  renderWithRouter(<ComparisonView project={PROJECT} id={1} />);

  fireEvent.click(await screen.findByRole("button", { name: "Stop comparison" }));
  const dialog = within(screen.getByRole("dialog", { name: "Stop this comparison?" }));
  expect(dialog.getByText(/the 4 others never start\. The 7 that ended stay/)).toBeInTheDocument();
  expect(stops).toBe(0);
  fireEvent.click(dialog.getByRole("button", { name: "Stop comparison" }));

  expect((await openMore()).getByRole("button", { name: "Compare again" })).toBeEnabled();
  const header = within(screen.getByRole("banner"));
  expect(header.getByText("Stopped")).toBeInTheDocument();
  expect(header.getByText("7 of 12")).toBeInTheDocument();
  expect(screen.queryByRole("dialog", { name: "Stop this comparison?" })).toBeNull();
});

test.each<[string, Partial<Schemas["ComparisonOut"]>]>([
  ["the experiment is no longer declared", { declared: false }],
  [
    "a benchmark task was deleted",
    { task_results: COMPARISON.task_results.map((task) => ({ ...task, deleted: true })) },
  ],
])("a comparison is kept, and not compared again, once %s", async (_, fields) => {
  serveComparison({ ...COMPARISON, ...fields });
  renderWithRouter(<ComparisonView project={PROJECT} id={1} />);

  expect(await screen.findByRole("button", { name: "Compare again" })).toBeDisabled();
  expect(await screen.findByRole("table", { name: "Result" })).toBeInTheDocument();
});

test("the report shows its next step and ranking, and its text on demand", async () => {
  serveComparison({
    ...COMPARISON,
    report: {
      next_step: "try_live",
      best_setup: "tool",
      summary: "tool costs 35% less.",
      run_id: "analysis1",
      recorded_at: "2026-12-10T19:00:00Z",
      ranking: [
        { setup: "tool", reason: "Cheaper." },
        { setup: "default", reason: "Dearer." },
      ],
      report: "Twelve runs on one past task.",
    },
  });
  renderWithRouter(<ComparisonView project={PROJECT} id={1} />);

  const report = within(await screen.findByRole("region", { name: "Report" }));
  expect(report.getByText("Try on live runs", { selector: "strong" })).toBeInTheDocument();
  expect(report.getAllByRole("listitem").map((item) => item.textContent)).toEqual([
    "tool Cheaper.",
    "default Dearer.",
  ]);
  fireEvent.click(report.getByRole("button", { name: "Read the report" }));
  expect(report.getByText("Twelve runs on one past task.")).toBeInTheDocument();
});

test("Analyze asks for a stopped comparison's report, then the page says how many runs are left to score", async () => {
  const stopped = { ...COMPARISON, state: "stopped" as const, runs_ended: 7 };
  serveComparison(stopped);
  server.use(
    http.post("/api/v1/projects/{project}/comparisons/{comparison_id}/analyze", ({ response }) => {
      serveComparison({ ...stopped, runs_left_to_score: 4 });
      return response(201).json({ run_id: null, runs_left_to_score: 4 });
    }),
  );
  renderWithRouter(<ComparisonView project={PROJECT} id={1} />);

  expect(await screen.findByText("No report")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Analyze" }));

  expect(await screen.findByText(/^4 runs left to score\./)).toBeInTheDocument();
  expect(screen.queryByText("No report")).toBeNull();
  expect(screen.getByRole("button", { name: "Analyze" })).toBeDisabled();
});

test("a benchmark task only a comparison runs says so beside its own state", async () => {
  serveImprove();
  server.use(
    http.get("/api/v1/projects/{project}/benchmarks", ({ response }) =>
      response(200).json(
        TASKS.map((task) => ({ ...task, comparisons: [{ id: 7, experiment: "verify_tool" }] })),
      ),
    ),
  );
  renderWithRouter(<BenchmarksView project={PROJECT} />);

  const row = await screen.findByRole("row", { name: /Rename the seeded runs/ });
  expect(within(row).getByText("Never run")).toBeInTheDocument();
  await waitFor(() => {
    expect(within(row).getByRole("link", { name: "In a comparison" })).toHaveAttribute(
      "href",
      `/projects/${PROJECT}/improve/comparisons/7`,
    );
  });
});
