import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { BenchmarksView } from "@/components/improve/benchmarks-view";
import { ComparisonView } from "@/components/improve/comparison-page";
import {
  COMPARISON,
  LEFT_OUT,
  result,
  RESULTS,
  serveComparison,
} from "@/components/improve/comparisons.fixtures";
import { ComparisonsView } from "@/components/improve/comparisons-view";
import { PROJECT, serveImprove, TASKS } from "@/components/improve/improve.fixtures";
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

  expect(await screen.findByRole("button", { name: "Compare again" })).toBeEnabled();
  const header = within(screen.getByRole("banner"));
  expect(header.getByText("Stopped")).toBeInTheDocument();
  expect(header.getByText("7 of 12")).toBeInTheDocument();
  expect(screen.queryByRole("dialog")).toBeNull();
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
      best_variant: "tool",
      summary: "tool costs 35% less.",
      run_id: "analysis1",
      recorded_at: "2026-12-10T19:00:00Z",
      ranking: [
        { variant: "tool", reason: "Cheaper." },
        { variant: "default", reason: "Dearer." },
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
