import { expect, test } from "vitest";

import { dayTitle } from "@/lib/day-chart";

// A per-day tooltip's title: the current UTC day is not over, so its figures read "so far".

test("the current UTC day reads so far, an earlier day does not", () => {
  const now = new Date("2026-11-29T00:30:00Z"); // still Nov 28 west of UTC: the day is UTC's
  expect(dayTitle("2026-11-29", now)).toBe("Nov 29, so far");
  expect(dayTitle("2026-11-28", now)).toBe("Nov 28");
});
