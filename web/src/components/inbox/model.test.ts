import { expect, test } from "vitest";

import { gateOf, groupInbox, reviewReasons } from "@/components/inbox/model";
import { notification } from "@/test/fixtures";

const NOW = new Date(2026, 10, 29, 15, 0); // local time: Sunday 29 Nov 2026, 15:00
const at = (day: number, hour: number) => new Date(2026, 10, day, hour).toISOString();

test("the inbox groups by task, each task in the section of its newest notification", () => {
  const items = [
    notification({ id: 5, run_id: "a2", task_key: "gh:o/r#1", created_at: at(29, 9) }),
    notification({ id: 4, run_id: "b", task_key: "gh:o/r#2", created_at: at(27, 12) }),
    // an earlier run of the same task: older, but its task's newest is today
    notification({ id: 3, run_id: "a1", task_key: "gh:o/r#1", created_at: at(20, 12) }),
    notification({ id: 2, run_id: null, task_key: null, created_at: at(23, 8) }), // the first day of this week
    notification({ id: 1, run_id: "c", task_key: "gh:o/r#3", created_at: at(22, 23) }),
  ];

  const sections = groupInbox(items, NOW).map(({ day, groups }) => [
    day,
    groups.map((group) => group.items.map((item) => item.id)),
  ]);

  expect(sections).toEqual([
    ["Today", [[5, 3]]],
    ["This week", [[4], [2]]],
    ["Older", [[1]]],
  ]);
});

test("a gate notification names its gate; a review's reasons are read from its body", () => {
  expect(gateOf(notification({ dedupe_key: "r1:gate:checks-2" }))).toBe("checks-2");
  expect(gateOf(notification({ kind: "run_failed", dedupe_key: "r1:run_failed" }))).toBeUndefined();
  const body = "https://github.com/o/r/pull/1\n\nWhy a review:\n- touches the API\n- large diff";
  expect(reviewReasons(body)).toEqual(["touches the API", "large diff"]);
});
