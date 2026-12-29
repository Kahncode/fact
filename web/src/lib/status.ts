// The statuses the design draws (docs/design/foundations.md, Colour): a run's, step's, task's or project's
// state maps to one of them, and a component takes it typed, never a `bg-status-*` class string.

export type Status = "queued" | "waiting" | "running" | "paused" | "passed" | "failed";

/** Each dot's fill, for the one place that draws it (`StatusDot`); `paused` is an icon there, not a dot. */
export const STATUS_FILL: Record<Exclude<Status, "paused">, string> = {
  queued: "bg-status-queued",
  waiting: "bg-status-waiting",
  running: "bg-status-running",
  passed: "bg-status-passed",
  failed: "bg-status-failed",
};
