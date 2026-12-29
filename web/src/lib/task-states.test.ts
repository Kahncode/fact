import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { API_STATE_STATUS, STATUS_LABELS, STATUS_TONES, TASK_STATUSES } from "@/lib/task-states";

test("each state has its word and tone: Idea queued, Planning running", () => {
  expect(TASK_STATUSES.map((state) => STATUS_LABELS[state])).toEqual([
    "Idea",
    "Planning",
    "Planned",
    "Ready",
    "Running",
    "Paused",
    "Needs you",
    "In review",
    "Done",
    "Dropped",
    "Closed",
  ]);
  expect([STATUS_TONES.idea, STATUS_TONES.planning]).toEqual(["queued", "running"]);
});

test.each<[Schemas["TaskState"], string]>([
  ["idea", "Idea"],
  ["planned", "Planned"],
  ["ready", "Ready"],
  ["blocked", "Ready"],
  ["running", "Running"],
  ["needs_human", "Needs you"],
  ["closed", "Closed"],
])("the API state %s alone reads %s: blocked folds into Ready", (state, label) => {
  expect(STATUS_LABELS[API_STATE_STATUS[state]]).toBe(label);
});
