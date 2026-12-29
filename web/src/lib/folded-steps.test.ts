import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { foldedInto, panelStepLabel, panelSteps, shownSteps } from "@/lib/folded-steps";
import { STANDARD, stepsOf } from "@/test/run-graph";

// a project's own folded step, beside the framework's `checkpoint` and `push`
const MANIFEST = STANDARD.map((stage) =>
  stage.id === "setup"
    ? { ...stage, id: "warm", label: "Warm the cache", place: "folded" as const }
    : stage,
);

type End = NonNullable<Schemas["RunDetail"]["end"]>;
const endOf = (stage: string, attempt = 1, cause: End["cause"] = "not_passed"): End => ({
  stage,
  attempt,
  cause,
});
const runOf = (end: End | null, ...stages: string[]) => ({
  steps: stepsOf(...stages),
  manifest: MANIFEST,
  end,
});

test.each([
  ["passed", null, ["implement", "warm", "push", "open_pr"], ["implement", "open_pr"]],
  ["the push that ended it", endOf("push"), ["implement", "push!"], ["implement", "push"]],
  ["a project's that ended it", endOf("warm"), ["implement", "warm!"], ["implement", "warm"]],
  [
    "follow-ups filed after",
    endOf("push"),
    ["learn", "push!", "follow_ups"],
    ["learn", "push", "follow_ups"],
  ],
  [
    "the attempt that ended it alone",
    endOf("checkpoint", 2),
    ["implement", "checkpoint!", "lint", "checkpoint!"],
    ["implement", "lint", "checkpoint"],
  ],
  // the run went on past the checkpoint, then ended with no step to blame: a stop, a branch taken over
  ["a failed checkpoint", null, ["implement", "checkpoint!", "lint"], ["implement", "lint"]],
  ["another step's end", endOf("lint"), ["implement", "warm!", "lint!"], ["implement", "lint"]],
  ["an error of the code", endOf("warm", 1, "code_error"), ["implement", "warm!"], ["implement"]],
] as const)(
  "no view lists a folded step but the one that ended the run: %s",
  (_, end, ran, shown) => {
    expect(shownSteps(runOf(end, ...ran)).map((step) => step.stage_id)).toEqual(shown);
  },
);

test("the folded step a run ended on has a panel of its own, its earlier ones staying with theirs", () => {
  const run = runOf(endOf("push", 2), "learn", "push", "open_pr", "push!");
  const [learn, first, , last] = run.steps;
  if (!learn || !first || !last) throw new Error("no steps");

  expect(foldedInto(run).get(first.id)).toBe(learn);
  expect(panelSteps(run, last)).toEqual([last]);
  expect(panelStepLabel(run, last)).toBe("Attempt 2");
  expect(panelStepLabel(run, first)).toBe("Push 1");
});
