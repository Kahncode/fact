import { expect, test } from "vitest";

import { foldedInto, panelStepLabel, panelSteps, shownSteps } from "@/lib/folded-steps";
import { STANDARD, stepsOf } from "@/test/run-graph";

// a project's own folded step, beside the framework's `checkpoint` and `push`
const MANIFEST = STANDARD.map((stage) =>
  stage.id === "setup"
    ? { ...stage, id: "warm", label: "Warm the cache", place: "folded" as const }
    : stage,
);

const runOf = (outcome: "failed" | "succeeded" | null, ...stages: string[]) => ({
  steps: stepsOf(...stages).map((step) =>
    // a checkpoint that failed while the run went on
    step.stage_id === "checkpoint" && step.outcome !== "passed"
      ? { ...step, outputs: { warning: "the push failed" } }
      : step,
  ),
  manifest: MANIFEST,
  outcome,
});

test.each([
  ["passed", "succeeded", ["implement", "warm", "push", "open_pr"], ["implement", "open_pr"]],
  ["the push that ended it", "failed", ["implement", "push!"], ["implement", "push"]],
  ["a project's that ended it", "failed", ["implement", "warm!"], ["implement", "warm"]],
  [
    "follow-ups filed after",
    "failed",
    ["learn", "push!", "follow_ups"],
    ["learn", "push", "follow_ups"],
  ],
  ["the run going on", null, ["implement", "warm!"], ["implement"]],
  [
    "the run went on",
    "failed",
    ["implement", "warm!", "lint", "review!"],
    ["implement", "lint", "review"],
  ],
  ["the run went on well", "succeeded", ["implement", "warm!", "lint"], ["implement", "lint"]],
  ["a failed step's checkpoint", "failed", ["implement!", "checkpoint!"], ["implement"]],
] as const)(
  "no view lists a folded step but the one that ended the run: %s",
  (_, outcome, ran, shown) => {
    expect(shownSteps(runOf(outcome, ...ran)).map((step) => step.stage_id)).toEqual(shown);
  },
);

test("the folded step a run ended on has a panel of its own, its earlier ones staying with theirs", () => {
  const run = runOf("failed", "learn", "push", "open_pr", "push!");
  const [learn, first, , last] = run.steps;
  if (!learn || !first || !last) throw new Error("no steps");

  expect(foldedInto(run).get(first.id)).toBe(learn);
  expect(panelSteps(run, last)).toEqual([last]);
  expect(panelStepLabel(run, last)).toBe("Attempt 2");
  expect(panelStepLabel(run, first)).toBe("Push 1");
});
