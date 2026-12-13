import { screen } from "@testing-library/react";
import type { ReactElement } from "react";
import { expect, test } from "vitest";

import { BenchmarkTaskView } from "@/components/improve/benchmark-task";
import { BenchmarksView } from "@/components/improve/benchmarks-view";
import { ExperimentView } from "@/components/improve/experiment-page";
import { ExperimentsView } from "@/components/improve/experiments-view";
import { BENCH, PROJECT, serveImprove } from "@/components/improve/improve.fixtures";
import { ScorersView } from "@/components/improve/scorers-view";
import { AI_EDIT_ADMINS } from "@/components/settings/ai-edit";
import { VIEWER_HINT } from "@/lib/access";
import { asSignedIn, expectReadOnly } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";

// A `read` viewer sees every Improve action disabled with the viewer's tooltip; a member sees the ones that open AI edit
// (an admin's, as AI edit is) disabled with AI edit's.

const VIEWS: [string, ReactElement, string[]][] = [
  ["Benchmarks", <BenchmarksView project={PROJECT} />, ["Add task", "Compare", "Run"]],
  ["a benchmark task", <BenchmarkTaskView project={PROJECT} taskKey={BENCH} />, ["Run"]],
  ["Experiments", <ExperimentsView project={PROJECT} />, ["New experiment"]],
  [
    "an experiment",
    <ExperimentView project={PROJECT} name="verify_tool" />,
    ["Analyze", "Ship", "Stop"],
  ],
  ["Scorers", <ScorersView project={PROJECT} />, ["New scorer", "Score past runs"]],
];

test.each(VIEWS)("a reader sees %s's actions off, saying why", async (_, view, actions) => {
  serveImprove();
  renderWithRouter(asSignedIn("read", view));

  for (const name of actions) {
    const [button] = await screen.findAllByRole("button", { name });
    if (!button) throw new Error(`no ${name}`);
    await expectReadOnly(button, VIEWER_HINT);
  }
});

const AI_EDITS: [string, ReactElement, string[]][] = [
  ["Experiments", <ExperimentsView project={PROJECT} />, ["New experiment"]],
  ["an experiment", <ExperimentView project={PROJECT} name="verify_tool" />, ["Ship", "Stop"]],
  ["Scorers", <ScorersView project={PROJECT} />, ["New scorer"]],
];

test.each(AI_EDITS)(
  "a member sees %s's AI edit actions off, as AI edit is an admin's",
  async (_, view, actions) => {
    serveImprove();
    renderWithRouter(asSignedIn("write", view));

    for (const name of actions) {
      await expectReadOnly(await screen.findByRole("button", { name }), AI_EDIT_ADMINS);
    }
    if (actions.includes("Ship"))
      expect(screen.getByRole("button", { name: "Analyze" })).toBeEnabled();
  },
);
