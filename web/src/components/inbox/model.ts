import type { Schemas } from "@/api/client";
import { apiDate } from "@/lib/format";
import { heldReason } from "@/lib/holds";
import { priorityRank } from "@/lib/tasks-search";

// What the inbox reads from a notification and its run, apart from how it is shown
// (docs/spec/11-ui-and-notifications.md, Inbox).

export type Notification = Schemas["NotificationOut"];
export type RunDetail = Schemas["RunDetail"];
type Task = Schemas["TaskOut"];

/** The background class of a notification's severity dot (Home's inbox widget). */
export const SEVERITY_DOT: Record<string, string> = {
  error: "bg-status-failed",
  warning: "bg-status-waiting",
  info: "bg-status-running",
};

/** The background class of each kind's dot in the list; an unknown kind is grey. */
export const KIND_DOT: Record<string, string> = {
  gate_waiting: "bg-status-waiting",
  prs_ready: "bg-status-running",
  run_failed: "bg-status-failed",
  error: "bg-status-failed",
  task_held: "bg-status-waiting",
  usage_wait: "bg-status-queued",
  run_finished: "bg-status-passed",
  step_notice: "bg-status-running",
};

/**
 * The kinds that only inform (`fact.core.enums.INFORMATIONAL_KINDS`): read, they leave the inbox. A failed run and a
 * usage pause ask nothing: the scheduler retries a failure, a hold asks what a person must do, a pause resumes.
 */
export const INFORMS: ReadonlySet<string> = new Set([
  "run_finished",
  "step_notice",
  "run_failed",
  "usage_wait",
]);

/** Each kind in a few words, for the pane's line of what is asked. */
export const KIND_LABELS: Record<string, string> = {
  gate_waiting: "Question",
  prs_ready: "Review",
  run_failed: "Run failed",
  error: "Error",
  task_held: "Held",
  usage_wait: "Usage limit",
  run_finished: "Run finished",
  step_notice: "Notice",
};

/**
 * One row of the list: a task's notifications together, newest first (`items[0]` is the one the row shows and opens);
 * a notification without a task (a factory item) is a row of its own.
 */
export interface InboxRow {
  key: string;
  taskKey: string | null;
  items: Notification[];
}

function rowKey(item: Notification): string {
  if (item.task_key) return `task:${item.task_key.toLowerCase()}`;
  return item.run_id ? `run:${item.run_id}` : `notification:${String(item.id)}`;
}

/** Group the notifications into one row per task; `items` come newest first, as the API lists them. */
export function groupRows(items: readonly Notification[]): InboxRow[] {
  const rows = new Map<string, InboxRow>();
  for (const item of items) {
    const key = rowKey(item);
    const row = rows.get(key) ?? { key, taskKey: item.task_key ?? null, items: [] };
    row.items.push(item);
    rows.set(key, row);
  }
  return [...rows.values()];
}

export type InboxSort = "priority" | "newest";

function newest(row: InboxRow): number {
  return Math.max(...row.items.map((item) => apiDate(item.created_at).getTime()));
}

/**
 * The rows in the sort's order: by their task's priority (effective, as the scheduler ranks it), then newest first;
 * or newest first. A row whose task the mirror does not hold (a factory item) ranks after every priority.
 */
export function sortRows(
  rows: readonly InboxRow[],
  sort: InboxSort,
  taskOf: (row: InboxRow) => Task | undefined,
): InboxRow[] {
  const rank = (row: InboxRow) => {
    const task = taskOf(row);
    return task ? priorityRank(task.effective_priority ?? task.priority) : Infinity;
  };
  // two rows without a priority give NaN, which falls through to their age as 0 does
  return [...rows].sort(
    (a, b) => (sort === "priority" ? rank(a) - rank(b) : 0) || newest(b) - newest(a),
  );
}

/** Its first paragraph, or its first line, trimmed: what a list row has room for. */
function lead(text: string): string {
  return (text.trim().split(/\n\s*\n/)[0] ?? "").split("\n")[0]?.trim() ?? "";
}

const PR_NUMBER = /\/pull\/(\d+)/;
const ASK_AT_GATE = "Approve or reject it in the inbox.";

/** What the item needs, in one muted line under the row's title. */
export function askOf(item: Notification): string {
  const body = lead(item.body);
  switch (item.kind) {
    case "gate_waiting":
      return body && body !== ASK_AT_GATE ? `The agent asks: ${body}` : "Waits for a human";
    case "prs_ready": {
      const number = item.link ? PR_NUMBER.exec(item.link)?.[1] : undefined;
      return number ? `PR #${number} waits for your review` : "Its PRs wait for your review";
    }
    case "run_failed":
      return `Run failed${body ? `: ${body}` : ""}`;
    case "task_held": {
      const reason = heldReason(item.title);
      return reason ? `Held: ${reason}` : "Needs you";
    }
    case "usage_wait":
      return "Paused on the Claude usage limit";
    default:
      return body || item.title;
  }
}

const GATE_KEY = ":gate:";

/** The gate a `gate_waiting` notification asks about, from its key `<run id>:gate:<gate id>`. */
export function gateOf(item: Notification): string | undefined {
  if (item.kind !== "gate_waiting" || !item.run_id) {
    return undefined;
  }
  const at = item.dedupe_key.indexOf(GATE_KEY);
  return at < 0 ? undefined : item.dedupe_key.slice(at + GATE_KEY.length) || undefined;
}

/** A gate id's stage and attempt (`<stage>-<attempt>`), as the framework names gates. */
export function gateStage(gateId: string): { stage: string; attempt: number } | undefined {
  const match = /^(.+)-(\d+)$/.exec(gateId);
  return match?.[1] && match[2] ? { stage: match[1], attempt: Number(match[2]) } : undefined;
}

/** What the item's question or message says, without the gate's fixed "approve or reject" line. */
export function messageOf(item: Notification): string {
  return item.kind === "gate_waiting" ? item.body.replace(ASK_AT_GATE, "").trim() : item.body;
}

const REASONS_HEADING = "Why a review:";

/** A `prs_ready` notification's classification reasons: the list under "Why a review:" in its body. */
export function reviewReasons(body: string): string[] {
  const at = body.indexOf(REASONS_HEADING);
  if (at < 0) {
    return [];
  }
  return body
    .slice(at + REASONS_HEADING.length)
    .split("\n")
    .map((line) => line.trim())
    .filter((line) => line.startsWith("- "))
    .map((line) => line.slice(2));
}
