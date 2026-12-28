import { expect, test } from "vitest";

import { shownMoves, shownSteps } from "@/lib/folded-steps";
import { STANDARD, stepsOf } from "@/test/run-graph";

test("no view lists a folded step, unless it is the push that ended the run", () => {
  const shown = (...stages: string[]) =>
    shownSteps({ steps: stepsOf(...stages), manifest: STANDARD }).map((step) => step.stage_id);

  expect(shown("implement", "checkpoint", "push", "open_pr")).toEqual(["implement", "open_pr"]);
  expect(shown("implement", "checkpoint!", "push!")).toEqual(["implement", "push"]);
});

test("a move through the push goes on to Open PR", () => {
  const moves = [
    { source: "learn", target: "push" },
    { source: "push", target: "open_pr" },
  ];
  expect(shownMoves(moves)).toEqual([{ source: "learn", target: "open_pr" }]);
});
