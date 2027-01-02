import { expect, test } from "vitest";

import { TASK_STATUSES } from "@/lib/task-states";
import { taskStatus, type StatusDetail } from "@/lib/task-status";
import { PR, ended, held, type Task } from "@/lib/task-status.fixtures";
import { task } from "@/test/fixtures";

// A task in the queue or held: Ready with its place or reason, or Needs you when the hold is a person's.
test.each<[string, Task, string, StatusDetail | undefined]>([
  ["next", task({ position: 2 }), "Ready", { lineType: "position", position: 2 }],
  ["pool full", task({ position: 3, hold: "cap" }), "Ready", { lineType: "position", position: 3 }],
  ["pool full, held", held({ hold: "cap" }), "Ready", { lineType: "text", text: "pool full" }],
  [
    "no pool with its harness",
    held({ hold: "harness", hold_detail: "No runner pool has Claude Code" }),
    "Ready",
    { lineType: "text", text: "No runner pool has Claude Code" },
  ],
  ["no runner", held({ hold: "runners" }), "Ready", { lineType: "text", text: "no runner free" }],
  [
    "daily budget",
    held({ hold: "budget" }),
    "Ready",
    { lineType: "text", text: "daily budget reached" },
  ],
  [
    "needs a person, no run",
    held({ task_hold: "needs_human" }),
    "Needs you",
    { lineType: "text", text: "a task for you" },
  ],
  [
    "needs a person, run stopped",
    held({ task_hold: "needs_human", last_run: ended("stopped") }),
    "Needs you",
    { lineType: "text", text: "run stopped" },
  ],
  [
    "needs a person, PR closed",
    held({
      task_hold: "needs_human",
      last_run: ended("succeeded", { prs: [{ ...PR, state: "closed" }] }),
    }),
    "Needs you",
    { lineType: "text", text: "PR closed" },
  ],
  [
    "failed in a row",
    held({ task_hold: "needs_human", failed_runs: 3, last_run: ended("failed") }),
    "Needs you",
    { lineType: "text", text: "failed 3 times in a row" },
  ],
  [
    "failure cap",
    held({ task_hold: "failure_cap", failed_runs: 3 }),
    "Needs you",
    { lineType: "text", text: "failed 3 times in a row" },
  ],
  [
    "dependency",
    held({
      task_hold: "dependency",
      waiting_on: ["gh:acme/app#241"],
      blocked_by: ["gh:acme/app#241"],
    }),
    "Ready",
    { lineType: "keys", keys: ["gh:acme/app#241"] },
  ],
  [
    "hidden blocker",
    held({ task_hold: "dependency", waiting_on: [], blocked_by: [], waits_on_hidden: true }),
    "Ready",
    { lineType: "text", text: "a blocker fact cannot see" },
  ],
  [
    "parent",
    held({ task_hold: "parent", gated_by: "gh:acme/app#230", blocked_by: ["gh:acme/app#230"] }),
    "Ready",
    { lineType: "keys", keys: ["gh:acme/app#230"] },
  ],
  [
    "a chat open on it",
    held({ hold: "chat_open", task_hold: "chat_open" }),
    "Ready",
    { lineType: "chat", taskKey: "gh:acme/app#1" },
  ],
  [
    "paused project",
    held({ hold: "paused" }),
    "Ready",
    { lineType: "text", text: "project paused" },
  ],
  [
    "paused, its own hold first",
    held({ hold: "paused", task_hold: "parent", gated_by: "gh:acme/app#9" }),
    "Ready",
    { lineType: "keys", keys: ["gh:acme/app#9"] },
  ],
  [
    "incompatible",
    held({ hold: "incompatible" }),
    "Ready",
    { lineType: "text", text: "incompatible fact version" },
  ],
  [
    "factory problem",
    held({ hold: "factory" }),
    "Ready",
    { lineType: "text", text: "held by a factory problem" },
  ],
  [
    "ended, not offered again",
    held({ last_run: ended("nothing_to_do") }),
    "Ready",
    { lineType: "text", text: "not started yet" },
  ],
  [
    "parent without work type",
    held({ sub_issues: ["gh:acme/app#2", "gh:acme/app#3"] }),
    "Ready",
    { lineType: "text", text: "2 open sub-issues" },
  ],
  [
    "parent with open sub-issues is being worked, not waiting",
    held({
      task_hold: "dependency",
      waiting_on: ["gh:acme/app#2", "gh:acme/app#3"],
      blocked_by: ["gh:acme/app#2", "gh:acme/app#3"],
      sub_issues: ["gh:acme/app#2", "gh:acme/app#3"],
    }),
    "Ready",
    { lineType: "text", text: "2 open sub-issues" },
  ],
  [
    "a task waiting on a sub-issue and another task still waits on both",
    held({
      task_hold: "dependency",
      waiting_on: ["gh:acme/app#2", "gh:acme/app#9"],
      blocked_by: ["gh:acme/app#2", "gh:acme/app#9"],
      sub_issues: ["gh:acme/app#2"],
    }),
    "Ready",
    { lineType: "keys", keys: ["gh:acme/app#2", "gh:acme/app#9"] },
  ],
])("%s", (_case, input, label, detail) => {
  const status = taskStatus(input);
  expect([status.label, status.detail]).toEqual([label, detail]);
});

test("a held task joining Next up reads Ready after the tasks it waits on", () => {
  const status = taskStatus(held({ task_hold: "dependency" }), ["gh:acme/app#244"]);
  expect([status.label, status.detail]).toEqual([
    "Ready",
    { lineType: "after", keys: ["gh:acme/app#244"] },
  ]);
});

test("no state names a hold: every task reads one of the nine states", () => {
  const holds = [
    "needs_human",
    "failure_cap",
    "dependency",
    "parent",
    "paused",
    "incompatible",
    "factory",
  ] as const;
  for (const hold of [...holds, "cap", "runners", "pool_paused"] as const) {
    expect(TASK_STATUSES).toContain(taskStatus(held({ hold })).state);
    expect(["Ready", "Needs you"]).toContain(taskStatus(held({ hold })).label);
  }
});
