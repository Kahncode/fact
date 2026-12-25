import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { ExperimentView } from "@/components/improve/experiment-page";
import { ExperimentsView } from "@/components/improve/experiments-view";
import { EXPERIMENT, PROJECT, serveImprove } from "@/components/improve/improve.fixtures";
import { ScorersView } from "@/components/improve/scorers-view";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// Improve's views render what the API gives (docs/spec/experiments.md, The Improve tab): the
// fixtures' experiments and one, and the scorers (its benchmarks: `improve.benchmarks.test.tsx`).

const SAMPLE_OF_TWO = { n: 2, median: 1, low: 0.9, high: 1.1 };

function rowOf(table: string, name: string | RegExp) {
  const found = within(screen.getByRole("table", { name: table }))
    .getAllByRole("row")
    .find((row) => within(row).queryAllByText(name).length > 0);
  if (!found) throw new Error(`no row ${String(name)}`);
  return within(found);
}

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

test("an experiment's page compares each arm, hides its report until asked and splits by work type", async () => {
  serveImprove();
  const arms = EXPERIMENT.arms.map((arm) => ({ ...arm }));
  const tried = arms[1];
  if (!tried) throw new Error("no variant");
  const few = { ...tried, variant: "script", runs: 2, measures: { cost_usd: SAMPLE_OF_TWO } };
  server.use(
    http.get("/api/v1/projects/{project}/experiments/{name}", ({ response }) =>
      response(200).json({ ...EXPERIMENT, arms: [...arms, few] }),
    ),
  );
  renderWithRouter(<ExperimentView project={PROJECT} name="verify_tool" />);

  expect(await screen.findByText("The tool arm is cheaper at the same outcome.")).toBeVisible();
  expect(screen.getByRole("banner")).toHaveTextContent(
    "20 exposed runs: default 10, tool 8, script 2",
  );
  expect(screen.queryByRole("heading", { name: "What changed" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Read the report" }));
  expect(screen.getByRole("heading", { name: "What changed" })).toBeInTheDocument();

  const cost = rowOf("By arm", "Cost per run");
  expect(cost.getByText("$2.40")).toBeInTheDocument();
  expect(cost.getByText("−20%")).toHaveClass("text-status-passed");
  expect(cost.getByText("too few runs")).toBeInTheDocument(); // the third arm's own column
  // 9 of 10 against 7 of 8: their intervals overlap
  expect(rowOf("By arm", "Succeeded").getAllByText("no clear change")).not.toHaveLength(0);
  // a score says no better or worse
  expect(rowOf("By arm", "Code quality").getAllByText("+15%")[0]).toHaveClass(
    "text-muted-foreground",
  );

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
