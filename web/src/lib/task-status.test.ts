import { expect, test } from "vitest";

import { taskStatus, waitKeyLabel, type StatusDetail } from "@/lib/task-status";
import { PR, SCHEDULE, ended, type Task } from "@/lib/task-status.fixtures";
import { task } from "@/test/fixtures";

// Every state and every hold: the state's word and the detail line, never a sentence from the API. A hold that is not a
// person's reads Ready with its reason as the detail line.
test.each<[string, Task, string, StatusDetail | undefined]>([
  ["planned", task({ state: "planned", queue: "not_ready", position: null }), "Planned", undefined],
  [
    "idea",
    task({ state: "idea", queue: "not_ready", position: null, labels: ["fact:idea"] }),
    "Idea",
    undefined,
  ],
  [
    "idea that also carries fact:ready",
    task({
      state: "idea",
      queue: "not_ready",
      position: null,
      labels: ["fact:idea", "fact:ready"],
    }),
    "Idea",
    undefined,
  ],
  [
    "a human task waiting to be due names what it waits on",
    task({
      state: "planned",
      queue: "not_ready",
      position: null,
      labels: ["type:human", "fact:needs-human"],
      blocked_by: ["gh:acme/app#4"],
    }),
    "Planned",
    { lineType: "keys", keys: ["gh:acme/app#4"] },
  ],
  [
    "blocked, with no queue place",
    task({ state: "blocked", queue: null, blocked_by: ["gh:acme/app#4"] }),
    "Ready",
    { lineType: "keys", keys: ["gh:acme/app#4"] },
  ],
  [
    "needs a person, with no queue place",
    task({ state: "needs_human", queue: null }),
    "Needs you",
    { lineType: "text", text: "a task for you" },
  ],
  [
    "a scheduled task waiting for its next fire",
    task({ key: "fact:acme/nightly", state: "planned", queue: "not_ready", schedule: SCHEDULE }),
    "Ready",
    undefined,
  ],
  [
    "a scheduled task switched off",
    task({
      key: "fact:acme/nightly",
      state: "planned",
      queue: "not_ready",
      labels: ["fact:planned"],
      schedule: SCHEDULE,
    }),
    "Planned",
    undefined,
  ],
  [
    "done",
    task({
      state: "closed",
      queue: null,
      close_reason: "completed",
      last_run: ended("succeeded", { prs: [{ ...PR, state: "merged" }] }),
    }),
    "Done",
    { lineType: "pr", pr: { ...PR, state: "merged" } },
  ],
  [
    "dropped",
    task({ state: "closed", queue: null, close_reason: "not_planned" }),
    "Dropped",
    undefined,
  ],
  [
    "a duplicate",
    task({ state: "closed", queue: null, close_reason: "duplicate" }),
    "Dropped",
    undefined,
  ],
  [
    "dropped from fact (an internal task, a discarded session task)",
    task({ key: "fact:acme/plan-2", state: "closed", queue: null, close_reason: "dropped" }),
    "Dropped",
    undefined,
  ],
  [
    "deleted or moved by its tracker",
    task({ state: "closed", queue: null, close_reason: "transferred" }),
    "Closed",
    undefined,
  ],
])("%s", (_case, input, label, detail) => {
  const status = taskStatus(input);
  expect([status.label, status.detail]).toEqual([label, detail]);
});

test.each([
  ["gh:acme/app#12", "#12"],
  ["gh:ACME/App#12", "#12"],
  ["gh:acme/docs-site#12", "docs-site#12"],
  ["fact:acme/nightly", "acme/nightly"],
])("a waited-on %s reads %s from gh:acme/app#1", (key, label) => {
  expect(waitKeyLabel(key, "gh:acme/app#1")).toBe(label);
});
