// Status as the web app names it (web/src/lib/status.ts, web/src/lib/run-graph.ts): the dot's five statuses and the
// run graph node's, with the classes the app gives each.

export type Status = "queued" | "waiting" | "running" | "passed" | "failed";
export type NodeStatus = "not_started" | "running" | "passed" | "failed" | "skipped" | "waiting";

/** A status dot's fill (the app's `STATUS_FILL`). */
export const STATUS_FILL: Record<Status, string> = {
  queued: "bg-status-queued",
  waiting: "bg-status-waiting",
  running: "bg-status-running",
  passed: "bg-status-passed",
  failed: "bg-status-failed",
};

/** A node's 2 px border: its status, dashed when not started (the app's `NODE_STYLES`). */
export const NODE_STYLES: Record<NodeStatus, string> = {
  not_started: "border-dashed border-status-queued",
  running: "border-status-running",
  passed: "border-status-passed",
  failed: "border-status-failed",
  skipped: "border-dashed border-status-queued opacity-60",
  waiting: "border-status-waiting",
};

/** The status a node's dot shows (the app's `NODE_DOTS`). */
export const NODE_DOTS: Record<NodeStatus, Status> = {
  not_started: "queued",
  running: "running",
  passed: "passed",
  failed: "failed",
  skipped: "queued",
  waiting: "waiting",
};

/** A node's status in words (the app's `NODE_STATUS_LABELS`). */
export const NODE_STATUS_LABELS: Record<NodeStatus, string> = {
  not_started: "Not started",
  running: "Running",
  passed: "Passed",
  failed: "Failed",
  skipped: "Skipped",
  waiting: "Waiting for you",
};
