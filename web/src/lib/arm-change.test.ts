import { expect, test } from "vitest";

import { armChange, successEstimate } from "@/lib/arm-change";

const estimate = (median: number, low: number, high: number, n = 10) => ({ n, median, low, high });

test("a variant's change shows only with enough runs and intervals apart", () => {
  const base = estimate(3, 2.8, 3.2);

  expect(armChange(base, estimate(2, 1.9, 2.1))).toEqual({
    reading: "changed",
    before: 3,
    after: 2,
  });
  expect(armChange(base, estimate(2.6, 2.4, 2.8))).toEqual({ reading: "unclear" });
  expect(armChange(base, estimate(2, 1.9, 2.1, 4))).toEqual({ reading: "too_few" });
  expect(armChange(base, undefined)).toEqual({ reading: "none" });
});

test("the runs that succeeded have an interval, wide with few runs and never past 100%", () => {
  const all = successEstimate({ variant: "tool", runs: 5, outcomes: { succeeded: 5 } });

  expect(all?.median).toBe(1);
  expect(all?.high).toBe(1);
  expect(all?.low).toBeCloseTo(0.649, 3); // 5 / (5 + 1.645²)
  expect(successEstimate({ variant: "tool", runs: 0 })).toBeUndefined();
});
