// The five statuses the design colours (docs/design/foundations.md, Colour): a run's, step's, task's or project's
// state maps to one of them, and a component takes it typed, never a `bg-status-*` class string.

export type Status = "queued" | "waiting" | "running" | "passed" | "failed";

/** Each status' fill, for the one place that draws it (`StatusDot`, the run graph's bars). */
export const STATUS_FILL: Record<Status, string> = {
  queued: "bg-status-queued",
  waiting: "bg-status-waiting",
  running: "bg-status-running",
  passed: "bg-status-passed",
  failed: "bg-status-failed",
};

/** Each status' border, for a run graph node (its 2 px border is its status). */
export const STATUS_BORDER: Record<Status, string> = {
  queued: "border-status-queued",
  waiting: "border-status-waiting",
  running: "border-status-running",
  passed: "border-status-passed",
  failed: "border-status-failed",
};
