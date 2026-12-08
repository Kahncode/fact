import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { TASK_STATUSES } from "@/lib/task-states";
import { taskStatus, waitKeyLabel, type StatusDetail } from "@/lib/task-status";
import { task } from "@/test/fixtures";

type Task = Schemas["TaskOut"];
type Run = NonNullable<Task["last_run"]>;

const PR = {
  repo: "acme/app",
  number: 252,
  url: "https://github.com/acme/app/pull/252",
  merge_review: null,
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

const SCHEDULE = {
  cron: "0 3 * * *",
  next_fire: "2026-11-30T03:00:00Z",
  next_fire_from: "cron",
  file: ".fact/schedules/nightly.yaml",
  file_url: "https://github.com/acme/app/blob/HEAD/.fact/schedules/nightly.yaml",
} satisfies Task["schedule"];

const held = (fields: Partial<Task>) => task({ queue: "held", position: null, ...fields });
const ended = (outcome: string, fields: Partial<Run> = {}) =>
  run({ status: "finished", outcome, ...fields });

// Every state and every hold: the state's word and the detail line, never a sentence from the API. A hold that is not a
// person's reads Ready with its reason as the detail line.
test.each<[string, Task, string, StatusDetail | undefined]>([
  [
    "queued run",
    task({ queue: "running", last_run: run({ status: "queued" }) }),
    "Running",
    { lineType: "text", text: "starting" },
  ],
  [
    "running run",
    task({
      queue: "running",
      last_run: run({ stage: { id: "implement", label: "Implementing", status: "running" } }),
    }),
    "Running",
    { lineType: "text", text: "implementing" },
  ],
  [
    "planning run",
    task({ queue: "running", last_run: run({ status: "waiting", trigger: "plan" }) }),
    "Planning",
    undefined,
  ],
  [
    "planning run, on the task's page (no queue place)",
    task({ state: "idea", queue: null, last_run: run({ trigger: "plan" }) }),
    "Planning",
    undefined,
  ],
  [
    "at a gate",
    task({ queue: "running", last_run: run({ status: "waiting", waiting_for: "gate" }) }),
    "Needs you",
    { lineType: "text", text: "waiting for you" },
  ],
  [
    "review",
    task({
      queue: "running",
      last_run: run({ status: "waiting", waiting_for: "review", prs: [{ ...PR, state: "open" }] }),
    }),
    "In review",
    { lineType: "pr", pr: { ...PR, state: "open" } },
  ],
  [
    "CI",
    task({
      queue: "running",
      last_run: run({ waiting_for: "ci", prs: [{ ...PR, state: "open" }] }),
    }),
    "Running",
    { lineType: "pr", pr: { ...PR, state: "open" } },
  ],
  ["next", task({ position: 2 }), "Ready", { lineType: "position", position: 2 }],
  ["pool full", task({ position: 3, hold: "cap" }), "Ready", { lineType: "position", position: 3 }],
  ["pool full, held", held({ hold: "cap" }), "Ready", { lineType: "text", text: "pool full" }],
  ["no runner", held({ hold: "runners" }), "Ready", { lineType: "text", text: "no runner free" }],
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
    "parent",
    held({ task_hold: "parent", gated_by: "gh:acme/app#230", blocked_by: ["gh:acme/app#230"] }),
    "Ready",
    { lineType: "keys", keys: ["gh:acme/app#230"] },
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

test("a run going on links its status to the run", () => {
  const waiting = taskStatus(
    task({ queue: "running", last_run: run({ id: "r9", status: "waiting", waiting_for: "gate" }) }),
  );
  expect(waiting).toMatchObject({ label: "Needs you", runId: "r9" });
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

test.each([
  ["gh:acme/app#12", "#12"],
  ["gh:ACME/App#12", "#12"],
  ["gh:acme/docs-site#12", "docs-site#12"],
  ["fact:acme/nightly", "acme/nightly"],
])("a waited-on %s reads %s from gh:acme/app#1", (key, label) => {
  expect(waitKeyLabel(key, "gh:acme/app#1")).toBe(label);
});
