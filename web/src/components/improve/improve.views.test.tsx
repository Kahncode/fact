import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { BenchmarkTaskView } from "@/components/improve/benchmark-task";
import { BenchmarksView } from "@/components/improve/benchmarks-view";
import { ExperimentView } from "@/components/improve/experiment-page";
import { ExperimentsView } from "@/components/improve/experiments-view";
import { BENCH, EXPERIMENT, PROJECT, serveImprove } from "@/components/improve/improve.fixtures";
import { ScorersView } from "@/components/improve/scorers-view";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// Improve's views render what the API gives (docs/spec/experiments.md, The Improve tab): the
// fixtures' benchmark tasks, a task's timeline, the experiments and one, and the scorers.

function rowOf(table: string, name: string | RegExp) {
  const found = within(screen.getByRole("table", { name: table }))
    .getAllByRole("row")
    .find((row) => within(row).queryAllByText(name).length > 0);
  if (!found) throw new Error(`no row ${String(name)}`);
  return within(found);
}

test("Benchmarks lists each task with what it was copied from, its points, latest cost and its change", async () => {
  serveImprove();
  renderWithRouter(<BenchmarksView project={PROJECT} />);

  await screen.findByRole("table", { name: "Benchmark tasks" });
  const copied = rowOf("Benchmark tasks", "Retire the running label");
  expect(copied.getByText("gh:example/demo#1")).toBeInTheDocument();
  expect(await copied.findByText("3")).toBeInTheDocument(); // its points with no variant forced
  expect(copied.getByText("−10%")).toBeInTheDocument(); // $3.20 to $2.88
  expect(copied.getByText("2/3")).toBeInTheDocument();
  expect(
    copied.getByRole("img", {
      name: "Cost of Retire the running label over its points: $4.00, $3.20, $2.88",
    }),
  ).toBeInTheDocument();
  expect(
    rowOf("Benchmark tasks", "Rename the seeded runs").getByText("written by hand"),
  ).toBeInTheDocument();
  const nav = within(screen.getByRole("navigation", { name: "Improve" }));
  expect(nav.getByRole("link", { name: "Benchmarks 2" })).toHaveAttribute("aria-current", "page");
  expect(nav.getByRole("link", { name: "Scorers 2" })).toBeInTheDocument();
});

test("a benchmark task's page charts its timeline, marks the config change and switches to a comparison", async () => {
  serveImprove();
  renderWithRouter(<BenchmarkTaskView project={PROJECT} taskKey={BENCH} />);

  expect(
    await screen.findByRole("heading", { name: "Retire the running label" }),
  ).toBeInTheDocument();
  expect(screen.getByText("gh:example/demo#1")).toBeInTheDocument();
  expect(
    screen.getByRole("img", { name: "Cost per run: the median of each of 3 points" }),
  ).toBeInTheDocument();
  expect(
    screen.getByRole("img", { name: "Machine time per run: the median of each of 3 points" }),
  ).toBeInTheDocument();
  expect(screen.getAllByText("config 3f9c2a1")).toHaveLength(2); // the config change, marked on both charts
  expect(within(screen.getByRole("table", { name: "Points" })).getAllByRole("row")).toHaveLength(4);

  fireEvent.click(screen.getByRole("button", { name: "verify_tool: variants" }));

  const compared = within(screen.getByRole("table", { name: "Points" }));
  expect(compared.getAllByRole("row")).toHaveLength(3);
  expect(compared.getByText("tool")).toBeInTheDocument();
});

test("Experiments lists the active ones then the ended, with their arms, exposed runs and latest report", async () => {
  serveImprove();
  renderWithRouter(<ExperimentsView project={PROJECT} />);

  await screen.findByRole("table", { name: "Experiments" });
  const active = rowOf("Experiments", "verify_tool");
  expect(active.getByText("default 50%")).toBeInTheDocument();
  expect(active.getByText("10 · 8")).toBeInTheDocument();
  expect(active.getByText("−20%")).toBeInTheDocument(); // cost, $3 to $2.40
  expect(active.getByText("Continue · directional")).toBeInTheDocument();
  expect(rowOf("Experiments", "session_labels").getByText("Not analysed yet")).toBeInTheDocument();
  const groups = screen.getAllByRole("columnheader").map((cell) => cell.textContent);
  expect(groups.filter((text) => text.includes(" · "))).toEqual(["Active · 1", "Ended · 1"]);
});

test("an experiment's page shows its tiles, its latest report and its arms split by work type", async () => {
  serveImprove();
  renderWithRouter(<ExperimentView project={PROJECT} name="verify_tool" />);

  const tiles = within(await screen.findByLabelText("verify_tool in numbers"));
  expect(tiles.getByText("18")).toBeInTheDocument();
  expect(tiles.getByText("−20% vs $3.00")).toBeInTheDocument();
  expect(screen.getByText("The tool arm is cheaper at the same outcome.")).toBeInTheDocument();
  expect(screen.getByRole("heading", { name: "What changed" })).toBeInTheDocument();
  expect(rowOf("By arm", "Cost per run").getByText("$2.40")).toBeInTheDocument();
  expect(rowOf("By arm", "Cost per run").getByText("−20%")).toHaveClass("text-status-passed");
  expect(rowOf("By arm", "code_quality").getByText("+5%")).toHaveClass("text-status-passed");

  fireEvent.click(screen.getByRole("button", { name: "By work type" }));

  const headings = screen.getAllByRole("columnheader").map((cell) => cell.textContent);
  expect(headings).toContain("feature · 1");
});

test("an experiment whose runs are being scored says how many are left, with Analyze off", async () => {
  serveImprove();
  server.use(
    http.get("/api/v1/projects/{project}/experiments/{name}", ({ response }) =>
      response(200).json({ ...EXPERIMENT, runs_left_to_score: 12 }),
    ),
  );
  renderWithRouter(<ExperimentView project={PROJECT} name="verify_tool" />);

  expect(await screen.findByText(/^12 runs left to score/)).toBeInTheDocument();
  expect(screen.getByRole("button", { name: "Analyze" })).toBeDisabled();
});

test("Scorers lists each scorer, what it scores, runs as and is used by", async () => {
  serveImprove();
  renderWithRouter(<ScorersView project={PROJECT} />);

  await screen.findByRole("table", { name: "Scorers" });
  const judge = rowOf("Scorers", "code_quality");
  expect(judge.getByText("Agent")).toBeInTheDocument();
  expect(judge.getByText("benchmarks")).toBeInTheDocument();
  expect(judge.getByText("$1.25")).toBeInTheDocument();
  const lines = rowOf("Scorers", "diff_shape");
  expect(lines.getByText("Script")).toBeInTheDocument();
  expect(lines.getByText("100%")).toBeInTheDocument();
});
