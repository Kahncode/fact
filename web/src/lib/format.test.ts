import { expect, test } from "vitest";

import { formatDuration, formatRelative, formatUsd } from "@/lib/format";

test.each([
  ["0", "$0.00"],
  ["1.425", "$1.43"],
  ["1234.5", "$1,234.50"],
])("formats %s USD as %s", (value, expected) => {
  expect(formatUsd(value)).toBe(expected);
});

const now = new Date("2026-11-29T12:00:00Z");
const ago = (seconds: number) => new Date(now.getTime() - seconds * 1000);

test.each([
  [30, "just now"],
  [50, "1 minute ago"],
  [5 * 60, "5 minutes ago"],
  [3 * 3_600, "3 hours ago"],
  [86_400, "yesterday"],
  [10 * 86_400, "last week"],
  [-2 * 3_600, "in 2 hours"],
])("%i seconds ago reads %s", (seconds, expected) => {
  expect(formatRelative(ago(seconds), now)).toBe(expected);
});

test.each([
  [0, "0s"],
  [45.7, "45s"],
  [185, "3m 05s"],
  [2 * 3_600 + 10 * 60 + 5, "2h 10m"],
  [3 * 86_400 + 4 * 3_600 + 59, "3d 4h"],
])("a duration of %f seconds reads %s", (seconds, expected) => {
  expect(formatDuration(seconds)).toBe(expected);
});
