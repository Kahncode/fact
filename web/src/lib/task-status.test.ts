import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { taskStatus, waitKeyLabel, type StatusDetail } from "@/lib/task-status";
import { task } from "@/test/fixtures";

type Task = Schemas["TaskOut"];
type Run = NonNullable<Task["last_run"]>;

const PR = {
  repo: "acme/app",
  number: 252,
  url: "https://github.com/acme/app/pull/252",
  label: null,
};

function run(fields: Partial<Run>): Run {
  return {
    id: "r1",
    status: "running",
    outcome: null,
    created_at: "2026-11-29T09:00:00Z",
    ...fields,
  };
}

const held = (fields: Partial<Task>) => task({ queue: "held", position: null, ...fields });
const ended = (outcome: string, fields: Partial<Run> = {}) =>
  run({ status: "finished", outcome, ...fields });

// Every case of the mockup's copy table: the words and the detail line, never a sentence from the API.
test.each<[string, Task, string, StatusDetail | undefined]>([
  [
    "queued run",
    task({ queue: "running", last_run: run({ status: "queued" }) }),
    "Starting",
    undefined,
  ],
  [
    "running run",
    task({
      queue: "running",
      last_run: run({ stage: { id: "implement", label: "Implementing", status: "running" } }),
    }),
    "Implementing",
    undefined,
  ],
  [
    "at a gate",
    task({ queue: "running", last_run: run({ status: "waiting", waiting_for: "gate" }) }),
    "Waiting for you",
    undefined,
  ],
  [
    "review",
    task({
      queue: "running",
      last_run: run({ status: "waiting", waiting_for: "review", prs: [{ ...PR, state: "open" }] }),
    }),
    "Waiting for review",
    { kind: "pr", pr: { ...PR, state: "open" } },
  ],
  [
    "CI",
    task({
      queue: "running",
      last_run: run({ waiting_for: "ci", prs: [{ ...PR, state: "open" }] }),
    }),
    "Waiting for CI",
    { kind: "pr", pr: { ...PR, state: "open" } },
  ],
  ["next", task({ position: 2 }), "Ready", { kind: "position", position: 2 }],
  ["pool full", task({ position: 3, hold: "cap" }), "Ready", { kind: "position", position: 3 }],
  [
    "needs a person, no run",
    held({ task_hold: "needs_human" }),
    "Needs you",
    { kind: "text", text: "a task for you" },
  ],
  [
    "needs a person, run stopped",
    held({ task_hold: "needs_human", last_run: ended("stopped") }),
    "Needs you",
    { kind: "text", text: "run stopped" },
  ],
  [
    "needs a person, PR closed",
    held({
      task_hold: "needs_human",
      last_run: ended("succeeded", { prs: [{ ...PR, state: "closed" }] }),
    }),
    "Needs you",
    { kind: "text", text: "PR closed" },
  ],
  [
    "failed in a row",
    held({ task_hold: "needs_human", failed_runs: 3, last_run: ended("failed") }),
    "Needs you",
    { kind: "text", text: "failed 3 times in a row" },
  ],
  [
    "failure cap",
    held({ task_hold: "failure_cap", failed_runs: 3 }),
    "Needs you",
    { kind: "text", text: "failed 3 times in a row" },
  ],
  [
    "dependency",
    held({
      task_hold: "dependency",
      waiting_on: ["gh:acme/app#241"],
      blocked_by: ["gh:acme/app#241"],
    }),
    "Waiting on",
    { kind: "keys", keys: ["gh:acme/app#241"] },
  ],
  [
    "parent",
    held({ task_hold: "parent", gated_by: "gh:acme/app#230", blocked_by: ["gh:acme/app#230"] }),
    "Waiting on parent",
    { kind: "keys", keys: ["gh:acme/app#230"] },
  ],
  ["paused project", held({ hold: "paused" }), "Paused", undefined],
  [
    "paused, its own hold first",
    held({ hold: "paused", task_hold: "parent", gated_by: "gh:acme/app#9" }),
    "Waiting on parent",
    { kind: "keys", keys: ["gh:acme/app#9"] },
  ],
  ["incompatible", held({ hold: "incompatible" }), "Incompatible", undefined],
  [
    "ended, not offered again",
    held({ last_run: ended("nothing_to_do") }),
    "Nothing to do",
    { kind: "text", text: "not started again" },
  ],
  [
    "parent without work type",
    held({ sub_issues: ["gh:acme/app#2", "gh:acme/app#3"] }),
    "Parent",
    { kind: "text", text: "2 open sub-issues" },
  ],
  [
    "parent with open sub-issues is being worked, not waiting",
    held({
      task_hold: "dependency",
      waiting_on: ["gh:acme/app#2", "gh:acme/app#3"],
      blocked_by: ["gh:acme/app#2", "gh:acme/app#3"],
      sub_issues: ["gh:acme/app#2", "gh:acme/app#3"],
    }),
    "Parent",
    { kind: "text", text: "2 open sub-issues" },
  ],
  [
    "a task waiting on a sub-issue and another task still waits on both",
    held({
      task_hold: "dependency",
      waiting_on: ["gh:acme/app#2", "gh:acme/app#9"],
      blocked_by: ["gh:acme/app#2", "gh:acme/app#9"],
      sub_issues: ["gh:acme/app#2"],
    }),
    "Waiting on",
    { kind: "keys", keys: ["gh:acme/app#2", "gh:acme/app#9"] },
  ],
  ["planned", task({ state: "planned", queue: "not_ready", position: null }), "Planned", undefined],
  [
    "done",
    task({
      state: "closed",
      queue: null,
      close_reason: "completed",
      last_run: ended("succeeded", { prs: [{ ...PR, state: "merged" }] }),
    }),
    "Done",
    { kind: "pr", pr: { ...PR, state: "merged" } },
  ],
  [
    "closed",
    task({ state: "closed", queue: null, close_reason: "not_planned" }),
    "Closed",
    undefined,
  ],
])("%s", (_case, input, label, detail) => {
  const status = taskStatus(input);
  expect([status.label, status.detail]).toEqual([label, detail]);
});

test("a run going on links its status to the run, and a usage pause says until when", () => {
  const paused = taskStatus(
    task({
      queue: "running",
      last_run: run({
        id: "r9",
        status: "waiting",
        waiting_for: "usage_limit",
        resume_at: "2026-11-30T14:00:00Z",
      }),
    }),
  );
  expect(paused).toMatchObject({ label: "Paused on usage limit", runId: "r9" });
  expect(paused.detail).toMatchObject({
    kind: "text",
    text: expect.stringMatching(/^until /) as string,
  });
});

test("a held task joining Next up reads Ready after the tasks it waits on", () => {
  const status = taskStatus(held({ task_hold: "dependency" }), ["gh:acme/app#244"]);
  expect([status.label, status.detail]).toEqual([
    "Ready",
    { kind: "after", keys: ["gh:acme/app#244"] },
  ]);
});

test.each([
  ["gh:acme/app#12", "#12"],
  ["gh:ACME/App#12", "#12"],
  ["gh:acme/docs-site#12", "docs-site#12"],
  ["fact:acme/nightly", "acme/nightly"],
])("a waited-on %s reads %s from gh:acme/app#1", (key, label) => {
  expect(waitKeyLabel(key, "gh:acme/app#1")).toBe(label);
});
