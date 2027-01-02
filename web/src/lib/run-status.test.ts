import { expect, test } from "vitest";

import { stepState, stepStatus } from "@/lib/run-status";
import { step } from "@/test/fixtures";

// What the steps table, the step's panel and its page say of a finished step; the graph reads the same rule.
test.each([
  {
    executor: "gate",
    outcome: "needs_human",
    endedHere: false,
    words: "Not approved",
    dot: "queued",
  },
  { executor: "gate", outcome: "needs_human", endedHere: true, words: "Needs you", dot: "waiting" },
  {
    executor: "agent",
    outcome: "needs_human",
    endedHere: false,
    words: "Needs you",
    dot: "waiting",
  },
  { executor: "agent", outcome: "stopped", endedHere: false, words: "Stopped", dot: "queued" },
] as const)("a $executor step that ended $outcome reads $words", (row) => {
  const finished = step({ executor: row.executor, outcome: row.outcome });
  const end = { stage: finished.stage_id, attempt: finished.attempt, cause: "not_passed" as const };
  const run = {
    outcome: row.endedHere ? ("needs_human" as const) : null,
    end: row.endedHere ? end : null,
    paused: null,
  };

  expect(stepState(finished, run)).toBe(row.words);
  expect(stepStatus(finished, run)).toBe(row.dot);
});
