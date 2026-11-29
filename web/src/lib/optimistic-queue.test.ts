import { expect, test } from "vitest";

import { optimisticQueue, type QueueTask } from "@/lib/optimistic-queue";

function task(id: string, fields: Partial<QueueTask> = {}): QueueTask {
  return {
    key: `gh:acme/app#${id}`,
    id,
    queue: "held",
    hold: "dependency",
    state: "blocked",
    labels: ["fact:ready"],
    blocked_by: [],
    priority: "medium",
    effective_priority: "medium",
    ...fields,
  };
}

const next = (id: string, fields: Partial<QueueTask> = {}) =>
  task(id, { queue: "next", hold: null, state: "ready", ...fields });
const on = (...ids: string[]) => ids.map((id) => `gh:acme/app#${id}`);

function joined(tasks: QueueTask[]) {
  return optimisticQueue(tasks).map(({ task: t, position, after }) => [t.id, position, after]);
}

test("a chain joins after Next up, each task after the one it waits on, the numbering continuing", () => {
  const tasks = [
    next("121"),
    next("122"),
    task("124", { blocked_by: on("123") }),
    task("123", { blocked_by: on("122") }),
  ];

  expect(joined(tasks)).toEqual([
    ["123", 3, on("122")],
    ["124", 4, on("123")],
  ]);
});

test("a diamond's join waits for both sides; the sides go by effective priority", () => {
  const tasks = [
    next("1"),
    task("2", { blocked_by: on("1"), effective_priority: "low" }),
    task("3", { blocked_by: on("1"), effective_priority: "high" }),
    task("4", { blocked_by: on("2", "3") }),
  ];

  expect(joined(tasks).map(([id]) => id)).toEqual(["3", "2", "4"]);
});

test("a task waiting on one outside the queue, or behind a task held for a person, does not join", () => {
  const tasks = [
    next("1"),
    task("2", { blocked_by: on("99") }), // 99 is not listed: not done, and nothing starts it
    task("3", {
      blocked_by: on("1"),
      labels: ["fact:ready", "fact:needs-human"],
      state: "needs_human",
    }),
    task("4", { blocked_by: on("3") }),
    task("5", { hold: "failure_cap" }),
    task("6", { hold: "parent", blocked_by: on("50") }),
  ];

  expect(joined(tasks)).toEqual([]);
});

test("a paused project's tasks still form the queue they would run in", () => {
  const paused = { queue: "held", hold: "paused" } as const;
  const tasks = [
    task("1", { ...paused, state: "ready" }),
    task("2", { ...paused, blocked_by: on("1") }),
    task("3", { ...paused, state: "needs_human", labels: ["fact:ready", "fact:needs-human"] }),
  ];

  expect(joined(tasks)).toEqual([
    ["1", 1, []],
    ["2", 2, on("1")],
  ]);
});
