import { expect, test } from "vitest";

import { formatChange, scoreLabel } from "@/lib/improve";

test("a change reads in whole percent with a true minus sign", () => {
  expect(formatChange(-0.2)).toBe("−20%");
  expect(formatChange(0.083)).toBe("+8%");
});

test("a score's name reads in words", () => {
  expect(["code_quality", "ci_fixes", "pr"].map(scoreLabel)).toEqual([
    "Code quality",
    "CI fixes",
    "PR",
  ]);
});
