import { expect, test } from "vitest";

import { labelEvery, niceScale, rollingAverage, weekTicks } from "@/lib/trend-chart";

test("a scale ends on a round step above the largest value, whole steps for counts", () => {
  expect(niceScale(38)).toEqual({ top: 40, ticks: [0, 10, 20, 30, 40] });
  expect(niceScale(11, true)).toEqual({ top: 15, ticks: [0, 5, 10, 15] }); // never 2.5
  expect(niceScale(3, true)).toEqual({ top: 3, ticks: [0, 1, 2, 3] }); // never a fraction of an action
  expect(niceScale(0, true)).toEqual({ top: 2, ticks: [0, 1, 2] });
});

test("the 7-day average covers the days there are at the start of the range", () => {
  expect(rollingAverage([2, 4, 6, 8, 10, 12, 14, 16])).toEqual([2, 3, 4, 5, 6, 7, 8, 10]);
});

test("dates are labelled weekly and on the last day, never crowding it", () => {
  expect(weekTicks(30)).toEqual([0, 7, 14, 21, 29]);
  expect(weekTicks(16)).toEqual([0, 7, 15]); // day 14 is too close to the last
  expect(weekTicks(7)).toEqual([0, 6]);
  expect(weekTicks(1)).toEqual([0]);
  expect(weekTicks(30, 14)).toEqual([0, 14, 29]);
  expect(labelEvery(30)).toBe(7);
  expect(labelEvery(8)).toBe(14); // a phone's columns: a label every two weeks
});
