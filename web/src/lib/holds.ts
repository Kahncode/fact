import type { Schemas } from "@/api/client";

// Why a ready task does not start now (`fact.core.scheduler.Hold`), in a few words: Home's "Up next" and the Tasks
// page.

export const HOLD_LABELS: Record<Schemas["Hold"], string> = {
  paused: "Project paused",
  needs_human: "Needs a person",
  dependency: "Waits on a dependency",
  parent: "Parent not ready",
  failure_cap: "Failed too often",
  cap: "Runner pool full",
  usage: "Usage limit",
  incompatible: "Incompatible fact version",
};

/** The order the Tasks page lists held tasks' groups in: what a person can release first. */
export const HOLD_ORDER: readonly Schemas["Hold"][] = [
  "needs_human",
  "failure_cap",
  "dependency",
  "parent",
  "paused",
  "usage",
  "cap",
  "incompatible",
];

type Hold = Schemas["Hold"];

/** What holds a whole project, hiding what else holds its tasks (the scheduler reads it first). */
const PROJECT_WIDE: ReadonlySet<Hold> = new Set(["paused", "incompatible"]);

/**
 * The most specific reason the task is held: the scheduler reports a paused (or incompatible) project before the
 * task's own hold, so a task carrying `fact:needs-human`, or waiting on others, says that instead.
 */
export function specificHold(
  task: Pick<Schemas["TaskOut"], "hold" | "state" | "labels" | "blocked_by">,
): Hold | null {
  const hold = task.hold ?? null;
  const needsHuman =
    task.state === "needs_human" || task.labels.some((l) => l.toLowerCase() === "fact:needs-human");
  if (needsHuman) return "needs_human";
  if (hold && PROJECT_WIDE.has(hold) && task.blocked_by.length > 0) return "dependency";
  return hold;
}
