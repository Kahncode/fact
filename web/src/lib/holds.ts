import type { Schemas } from "@/api/client";

// Why a ready task does not start now (`fact.core.scheduler.Hold`), in a few words: Home's "Up next" and the Tasks
// page.

export const HOLD_LABELS: Record<Schemas["Hold"], string> = {
  paused: "Project paused",
  budget: "Daily budget reached",
  needs_human: "Needs you",
  dependency: "Waiting on other tasks",
  parent: "Parent not ready",
  chat_open: "Chat open",
  failure_cap: "Failed too often",
  cap: "Runner pool full",
  runners: "No runner free",
  pool_paused: "Runner pool paused",
  incompatible: "Incompatible fact version",
  factory: "Held by a factory problem",
  halted: "Factory halted",
  upgrading: "Factory upgrading",
};

/** The order the Tasks page lists held tasks' groups in: what a person can release first. */
export const HOLD_ORDER: readonly Schemas["Hold"][] = [
  "needs_human",
  "failure_cap",
  "dependency",
  "parent",
  "chat_open",
  "paused",
  "budget",
  "pool_paused",
  "runners",
  "cap",
  "incompatible",
  "factory",
  "upgrading",
  "halted",
];

type Hold = Schemas["Hold"];
type Held = Pick<Schemas["TaskOut"], "hold" | "hold_detail" | "task_hold" | "task_hold_detail">;

/**
 * What holds the task itself, as the API names it (`task_hold`): a task carrying `fact:needs-human`, or waiting on
 * others, says that even while its whole project is paused (`hold`, what the scheduler reads first). Else the
 * project's hold, if any.
 */
export function taskHold(task: Pick<Held, "hold" | "task_hold">): Hold | null {
  return task.task_hold ?? task.hold ?? null;
}

/** Why `taskHold` holds the task, in the API's words. */
export function taskHoldDetail(task: Held): string {
  return task.task_hold ? task.task_hold_detail : task.hold_detail;
}

const HELD = /is held: (.+)$/;

/** Why a `task_held` notification holds its task, from its title ("<task> is held: <why>"); none for a run-less one. */
export function heldReason(title: string): string | undefined {
  return HELD.exec(title)?.[1];
}
