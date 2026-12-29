import { fireEvent, screen, within } from "@testing-library/react";
import type { ReactElement } from "react";
import { expect, test } from "vitest";

import { BenchmarkTaskView } from "@/components/improve/benchmark-task";
import { BenchmarksView } from "@/components/improve/benchmarks-view";
import { ComparisonView } from "@/components/improve/comparison-page";
import { COMPARISON, serveComparison } from "@/components/improve/comparisons.fixtures";
import { ComparisonsView } from "@/components/improve/comparisons-view";
import { ExperimentView } from "@/components/improve/experiment-page";
import { ExperimentsView } from "@/components/improve/experiments-view";
import {
  BENCH,
  benchRun,
  point,
  PROJECT,
  serveImprove,
} from "@/components/improve/improve.fixtures";
import { NewComparisonView } from "@/components/improve/new-comparison";
import { ScorerView } from "@/components/improve/scorer-page";
import { serveScorer } from "@/components/improve/scorer.fixtures";
import { ScorersView } from "@/components/improve/scorers-view";
import { AI_EDIT_ADMINS } from "@/components/settings/edit-button";
import { READ_ONLY_HINT, VIEWER_HINT } from "@/lib/access";
import { openMore } from "@/test/more-actions";
import { asReader, asSignedIn, expectReadOnly } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// A `read` viewer, signed in or a public project's visitor, sees every Improve action disabled with its tooltip; a member sees the ones that open AI edit
// (an admin's, as AI edit is) disabled with AI edit's.

// each view, its actions in view, and those behind `⋯`
const VIEWS: [string, ReactElement, string[], string[]?][] = [
  ["Benchmarks", <BenchmarksView project={PROJECT} />, ["Add task", "Run all"]],
  [
    "a benchmark task",
    <BenchmarkTaskView project={PROJECT} taskKey={BENCH} />,
    ["Run"],
    ["Delete"],
  ],
  ["Comparisons", <ComparisonsView project={PROJECT} />, ["New comparison", "Stop comparison"]],
  ["a comparison", <ComparisonView project={PROJECT} id={1} />, ["Compare again"]],
  ["New comparison", <NewComparisonView project={PROJECT} search={{ from: 1 }} />, ["Start"]],
  ["Experiments", <ExperimentsView project={PROJECT} />, ["New experiment"]],
  [
    "an experiment",
    <ExperimentView project={PROJECT} name="verify_tool" />,
    ["Analyze", "Ship", "Drop"],
    ["Run on a task", "Compare"],
  ],
  ["Scorers", <ScorersView project={PROJECT} />, ["New scorer", "Score past runs"]],
  [
    "a scorer",
    <ScorerView
      project={PROJECT}
      name="code_quality"
      search={{}}
      onSearchChange={() => undefined}
    />,
    ["Score past runs"],
  ],
];

// a public project's visitor and a signed-in viewer: each with its own tooltip
const READERS = [
  ["a visitor", (ui: ReactElement) => asReader(ui), READ_ONLY_HINT],
  ["a viewer", (ui: ReactElement) => asSignedIn("read", ui), VIEWER_HINT],
] as const;

test.each(
  READERS.flatMap(([who, as, hint]) =>
    VIEWS.map(
      ([name, view, actions, more = []]) => [who, name, view, actions, more, as, hint] as const,
    ),
  ),
)("%s sees %s's actions off, saying why", async (_, __, view, actions, more, as, hint) => {
  serveComparison();
  serveScorer();
  renderWithRouter(as(view));

  for (const name of actions) {
    const [button] = await screen.findAllByRole("button", { name });
    if (!button) throw new Error(`no ${name}`);
    await expectReadOnly(button, hint);
  }
  if (more.length === 0) return;
  const menu = await openMore();
  for (const name of more) await expectReadOnly(menu.getByRole("button", { name }), hint);
});

test.each(READERS)(
  "%s of a comparison no longer declared reads no single cause, as the pools are not theirs to read",
  async (_, as) => {
    serveComparison({ ...COMPARISON, declared: false }, []);
    renderWithRouter(as(<ComparisonView project={PROJECT} id={1} />));

    expect(
      await screen.findByText(/one of its runner pools\. This comparison is kept/),
    ).toBeVisible();
    expect(screen.queryByText(/The experiment has ended/)).toBeNull();
  },
);

test.each(READERS)("%s sees the pool a comparison's setups share", async (_, as) => {
  serveComparison(COMPARISON, []);
  renderWithRouter(as(<ComparisonView project={PROJECT} id={1} />));

  expect(
    await screen.findByText((_text, node) => node?.textContent === "On default"),
  ).toBeVisible();
});

test.each([
  ["on several pools sees each one's", ["studio", "cloud"], ["studio", "cloud"]],
  ["all on one pool sees no pool", ["studio", "studio"], []],
])("a reader of a benchmark task's runs %s", async (_, pools, shown) => {
  serveImprove([]);
  const runs = pools.map((pool, index) =>
    benchRun(`r${String(index)}`, 1, { pool: `${PROJECT}/${pool}` }),
  );
  server.use(
    http.get("/api/v1/projects/{project}/benchmarks/tasks/{key}/points", ({ response }) =>
      response(200).json([point(1, { run_list: runs })]),
    ),
  );
  renderWithRouter(asReader(<BenchmarkTaskView project={PROJECT} taskKey={BENCH} />));

  fireEvent.click(await screen.findByRole("tab", { name: "Runs 2" }));
  const table = within(screen.getByRole("table", { name: "Runs" }));
  expect(table.queryAllByRole("columnheader", { name: "Pool" })).toHaveLength(shown.length ? 1 : 0);
  expect(table.queryAllByText(/^(studio|cloud)$/).map((cell) => cell.textContent)).toEqual(shown);
});

test("a viewer sees New comparison's fields off, saying why", async () => {
  serveComparison();
  renderWithRouter(
    asSignedIn("read", <NewComparisonView project={PROJECT} search={{ from: 1 }} />),
  );

  const fields = [
    await screen.findByRole("combobox", { name: /Experiment/ }),
    screen.getByRole("combobox", { name: "Variant of setup 2" }),
    screen.getByRole("radio", { name: "Reference: setup 2" }),
    screen.getByRole("checkbox", { name: "Retire the running label" }),
    screen.getByRole("combobox", { name: /Another past task/ }),
    screen.getByRole("textbox", { name: /Runs each/ }),
  ];
  for (const field of fields) await expectReadOnly(field, VIEWER_HINT);
});

const AI_EDITS: [string, ReactElement, string[]][] = [
  ["Experiments", <ExperimentsView project={PROJECT} />, ["New experiment"]],
  ["an experiment", <ExperimentView project={PROJECT} name="verify_tool" />, ["Ship", "Drop"]],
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
