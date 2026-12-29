import type { Schemas } from "@/api/client";
import type { Status } from "@/lib/status";

// The eleven task states (docs/spec/ui-tasks.md, Task state): their order, words and tones, and the state
// an API task state alone reads as. `task-status.ts` tells which one a task is in.

/** The task states, in the order a task goes through them. */
export const TASK_STATUSES = [
  "idea",
  "planning",
  "planned",
  "ready",
  "running",
  "paused",
  "needs_you",
  "in_review",
  "done",
  "dropped",
  "closed",
] as const;
export type TaskStatusName = (typeof TASK_STATUSES)[number];

/** A closed task's states: the others are an open task's. */
export const CLOSED_STATUSES: readonly TaskStatusName[] = ["done", "dropped", "closed"];

/**
 * The Status filter's choices: every state but Closed, which only a task its tracker deleted or moved elsewhere shows
 * (Done and Dropped list the closed tasks).
 */
export const FILTER_STATUSES = TASK_STATUSES.filter(
  (state): state is Exclude<TaskStatusName, "closed"> => state !== "closed",
);

export const STATUS_LABELS: Record<TaskStatusName, string> = {
  idea: "Idea",
  planning: "Planning",
  planned: "Planned",
  ready: "Ready",
  running: "Running",
  paused: "Paused",
  needs_you: "Needs you",
  in_review: "In review",
  done: "Done",
  dropped: "Dropped",
  closed: "Closed",
};

/** The status each state's dot shows. */
export const STATUS_TONES: Record<TaskStatusName, Status> = {
  idea: "queued",
  planning: "running",
  planned: "queued",
  ready: "passed",
  running: "running",
  paused: "paused",
  needs_you: "waiting",
  in_review: "waiting",
  done: "passed",
  dropped: "queued",
  closed: "queued",
};

/** The state an API task state alone reads as, where nothing else of the task is known (a search result). */
export const API_STATE_STATUS: Record<Schemas["TaskState"], TaskStatusName> = {
  idea: "idea",
  planned: "planned",
  ready: "ready",
  blocked: "ready",
  running: "running",
  needs_human: "needs_you",
  closed: "closed",
};
