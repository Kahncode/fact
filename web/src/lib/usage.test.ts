import { expect, test } from "vitest";

import {
  byRoute,
  costUnknown,
  freshIn,
  fromStep,
  hasUsage,
  label,
  total,
  type Usage,
} from "@/lib/usage";
import CASE from "@/test/usage-case.json";

// The case `core/tests/test_step_usage.py` checks the cost comment's computation against: the run page's must agree.

const rows = CASE.steps.map(fromStep).filter(hasUsage);

function sums(usage: Usage) {
  return {
    steps: usage.attempt,
    duration_s: usage.durationS,
    turns: usage.turns,
    peak_context: usage.peakContext,
    uncached_input: freshIn(usage),
    cache_read: usage.cacheRead,
    cache_write: usage.cacheWrite,
    output: usage.tokensOut,
    unknown_costs: usage.unknownCosts,
  };
}

/** The case's numbers but its cost (a decimal string, compared apart) and route (the key). */
function expected(numbers: Record<string, unknown>) {
  return Object.fromEntries(
    Object.entries(numbers).filter(([key]) => key !== "cost" && key !== "route"),
  );
}

test("the rows are the shared case's steps with usage", () => {
  expect(
    rows.map((usage) => ({
      label: label(usage),
      attempt: usage.attempt,
      route: usage.route,
      uncached_input: freshIn(usage),
      cost: usage.cost,
      cost_unknown: costUnknown(usage),
      partial: usage.partial,
    })),
  ).toEqual(
    CASE.expected.rows.map((row) => ({
      ...row,
      cost: row.cost === null ? null : Number(row.cost),
    })),
  );
});

test("the total and the totals per harness and model match the shared case", () => {
  const summed = total(rows);
  expect(sums(summed)).toEqual(expected(CASE.expected.total));
  expect(summed.cost).toBeCloseTo(Number(CASE.expected.total.cost), 6);

  const routes = byRoute(rows);
  expect([...routes.keys()]).toEqual(CASE.expected.routes.map((row) => row.route));
  CASE.expected.routes.forEach((row, at) => {
    const group = total([...routes.values()][at] ?? []);
    expect(sums(group)).toEqual(expected(row));
    expect(group.cost).toBeCloseTo(Number(row.cost), 6);
  });
});
