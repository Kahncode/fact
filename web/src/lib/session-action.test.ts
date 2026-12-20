import { expect, test } from "vitest";

import { actionOutcome, type Action, type ActionStep } from "@/lib/session-action";

// How an action stands is read from its steps: a commit that stopped between two steps failed, though no step says so.

const AT = "2026-11-29T08:10:00Z";

function action(states: ActionStep["state"][], ended: boolean): Action {
  return {
    label: "Commit plan",
    started_at: AT,
    ended_at: ended ? AT : null,
    steps: states.map((state, index) => ({ step_id: String(index), label: "step", state })),
  };
}

test.each([
  [["passed", "running", "pending"], false, "running"],
  [["passed", "failed", "pending"], false, "failed"],
  [["passed", "failed", "pending"], true, "failed"],
  [["passed", "pending"], true, "failed"], // ended before its last step
  [["passed", "skipped", "passed"], true, "done"],
] as const)("steps %j, ended %s: %s", (states, ended, outcome) => {
  expect(actionOutcome(action([...states], ended))).toBe(outcome);
});
