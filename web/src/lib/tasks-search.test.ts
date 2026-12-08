import { expect, test } from "vitest";

import {
  matchesSearch,
  parseTasksSearch,
  showsClosed,
  withState,
  type TasksSearch,
} from "@/lib/tasks-search";
import { FILTER_STATUSES, TASK_STATUSES, type TaskStatusName } from "@/lib/task-states";
import { task } from "@/test/fixtures";

test("the planning phase filter is gone: ideas are a state, session tasks plain tasks", () => {
  expect(parseTasksSearch({ planning_phase: "draft" })).toEqual({});
});

test("a closed session task shows only under Done or Dropped, an open one everywhere", () => {
  const committed = task({
    key: "fact:acme/plan-3",
    state: "closed",
    queue: null,
    close_reason: "completed",
  });
  const abandoned = task({
    key: "fact:acme/plan-4",
    state: "closed",
    queue: null,
    close_reason: "dropped",
  });
  const going = task({ key: "fact:acme/plan-5", labels: [] });
  const dropped = task({
    key: "gh:acme/app#9",
    state: "closed",
    queue: null,
    close_reason: "not_planned",
  });
  const all = [committed, abandoned, going, dropped];
  expect(all.filter((each) => matchesSearch(each, {}))).toEqual([going, dropped]);
  expect(all.filter((each) => matchesSearch(each, { state: "done" }))).toEqual([committed]);
  expect(all.filter((each) => matchesSearch(each, { state: "dropped" }))).toEqual([
    abandoned,
    dropped,
  ]);
});

test("the Status filter is read from ?state= on its states (Closed is not one), and nothing else", () => {
  for (const state of FILTER_STATUSES) expect(parseTasksSearch({ state })).toEqual({ state });
  expect(parseTasksSearch({ state: "closed" })).toEqual({});
  expect(parseTasksSearch({ state: "blocked" })).toEqual({});
  expect(parseTasksSearch({ state: "needs_human" })).toEqual({});
});

const PR = {
  repo: "acme/app",
  number: 9,
  url: "https://github.com/acme/app/pull/9",
  merge_review: null,
};
const run = { id: "r1", outcome: null, created_at: "2026-12-01T09:00:00Z" };

// one task in each state, as the Tasks list holds them
const EACH: Record<TaskStatusName, ReturnType<typeof task>> = {
  idea: task({ key: "gh:acme/app#1", state: "idea", queue: "not_ready", labels: ["fact:idea"] }),
  planning: task({
    key: "gh:acme/app#2",
    state: "running",
    queue: "running",
    last_run: { ...run, status: "waiting", trigger: "plan" },
  }),
  planned: task({ key: "gh:acme/app#3", state: "planned", queue: "not_ready" }),
  ready: task({
    key: "gh:acme/app#4",
    state: "blocked",
    queue: "held",
    task_hold: "dependency",
    waiting_on: ["gh:acme/app#3"],
    blocked_by: ["gh:acme/app#3"],
  }),
  running: task({
    key: "gh:acme/app#5",
    state: "running",
    queue: "running",
    last_run: { ...run, status: "running" },
  }),
  needs_you: task({
    key: "gh:acme/app#6",
    state: "needs_human",
    queue: "held",
    task_hold: "needs_human",
  }),
  in_review: task({
    key: "gh:acme/app#7",
    state: "running",
    queue: "running",
    last_run: { ...run, status: "waiting", waiting_for: "review", prs: [{ ...PR, state: "open" }] },
  }),
  done: task({ key: "gh:acme/app#8", state: "closed", queue: null, close_reason: "completed" }),
  dropped: task({
    key: "gh:acme/app#9",
    state: "closed",
    queue: null,
    close_reason: "not_planned",
  }),
  closed: task({ key: "gh:acme/app#10", state: "closed", queue: null, close_reason: "deleted" }),
};

test.each(TASK_STATUSES)("the Status filter %s keeps the tasks in that state alone", (state) => {
  const kept = Object.values(EACH).filter((each) => matchesSearch(each, { state }));
  expect(kept).toEqual([EACH[state]]);
});

test("Done and Dropped list the closed tasks, every other state the open ones", () => {
  const closedOnes = FILTER_STATUSES.filter((state) => showsClosed(withState({}, state)));
  expect(closedOnes).toEqual(["done", "dropped"]);
  const back: TasksSearch = withState({ view: "all", closed: true, state: "done" }, "idea");
  expect(back).toEqual({ view: "all", state: "idea" });
  expect(showsClosed(withState({ closed: true }, undefined))).toBe(true); // All keeps the toggle
});
