import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { askOf, gateOf, groupRows, reviewReasons, sortRows } from "@/components/inbox/model";
import { notification } from "@/test/fixtures";

const at = (day: number, hour: number) => new Date(2026, 10, day, hour).toISOString();

test("one row per task, newest item first; a factory item is a row of its own", () => {
  const items = [
    notification({ id: 5, run_id: "a2", task_key: "gh:o/r#1", created_at: at(29, 9) }),
    notification({ id: 4, run_id: "b", task_key: "gh:o/r#2", created_at: at(27, 12) }),
    notification({ id: 3, run_id: "a1", task_key: "GH:o/r#1", created_at: at(20, 12) }), // an earlier run
    notification({ id: 2, run_id: null, task_key: null, created_at: at(23, 8) }),
  ];

  expect(groupRows(items).map((row) => row.items.map((item) => item.id))).toEqual([
    [5, 3],
    [4],
    [2],
  ]);
});

test("rows sort by their task's effective priority, then newest; or newest alone", () => {
  const rows = groupRows([
    notification({ id: 3, task_key: "gh:o/r#1", created_at: at(29, 9) }),
    notification({ id: 2, task_key: "gh:o/r#2", created_at: at(28, 9) }),
    notification({ id: 1, task_key: null, run_id: null, created_at: at(29, 10) }),
  ]);
  const priorities: Record<string, Partial<Schemas["TaskOut"]>> = {
    "gh:o/r#1": { priority: "low", effective_priority: "low" },
    "gh:o/r#2": { priority: "medium", effective_priority: "urgent" },
  };
  const taskOf = (row: (typeof rows)[number]) =>
    row.taskKey ? (priorities[row.taskKey] as Schemas["TaskOut"]) : undefined;
  const ids = (sort: "priority" | "newest") =>
    sortRows(rows, sort, taskOf).map((row) => row.items[0]?.id);

  expect(ids("priority")).toEqual([2, 3, 1]); // a factory item has no priority: last
  expect(ids("newest")).toEqual([1, 3, 2]);
});

test("a row says what its item needs", () => {
  expect(
    askOf(notification({ body: "Is the plan right?\n\nApprove or reject it in the inbox." })),
  ).toBe("Is the plan right?");
  expect(askOf(notification({ body: "Approve or reject it in the inbox." }))).toBe("waits for you");
  expect(
    askOf(
      notification({
        notification_type: "prs_ready",
        link: "https://github.com/o/r/pull/230",
        body: "",
      }),
    ),
  ).toBe("PR #230 waits for your review");
  expect(
    askOf(notification({ notification_type: "run_failed", body: "checks failed\nmore" })),
  ).toBe("checks failed");
  expect(
    askOf(
      notification({
        notification_type: "task_held",
        title: "gh:o/r#1 is held: 3 failed runs in a row",
      }),
    ),
  ).toBe("3 failed runs in a row");
});

test("a gate notification names its gate; a review's reasons are read from its body", () => {
  expect(gateOf(notification({ dedupe_key: "r1:gate:checks-2" }))).toBe("checks-2");
  expect(
    gateOf(notification({ notification_type: "run_failed", dedupe_key: "r1:run_failed" })),
  ).toBeUndefined();
  const body = "https://github.com/o/r/pull/1\n\nWhy a review:\n- touches the API\n- large diff";
  expect(reviewReasons(body)).toEqual(["touches the API", "large diff"]);
});
