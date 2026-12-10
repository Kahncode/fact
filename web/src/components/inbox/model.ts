import type { Schemas } from "@/api/client";
import { apiDate } from "@/lib/format";
import { heldReason } from "@/lib/holds";
import type { IconName } from "@/lib/icons";
import { priorityRank } from "@/lib/tasks-search";

// What the inbox reads from a notification and its run, apart from how it is shown
// (docs/spec/11-ui-and-notifications.md, Inbox).

export type Notification = Schemas["NotificationOut"];
export type RunDetail = Schemas["RunDetail"];
type Task = Schemas["TaskOut"];

/**
 * Each notification type's icon and tint (`NotificationTypeIcon`): what the item is, at a glance, wherever an item
 * shows.
 */
export const NOTIFICATION_TYPE_ICONS: Record<string, { icon: IconName; tone: string }> = {
  gate_waiting: { icon: "gate", tone: "bg-status-waiting/15 text-status-waiting" },
  prs_ready: { icon: "pr", tone: "bg-pr-open/15 text-pr-open" },
  run_failed: { icon: "failed", tone: "bg-status-failed/10 text-status-failed" },
  error: { icon: "error", tone: "bg-status-failed/10 text-status-failed" },
  task_held: { icon: "needsHuman", tone: "bg-status-waiting/15 text-status-waiting" },
  task_filed: { icon: "planned", tone: "bg-sage-soft text-sage-ink" },
  draft_saved: { icon: "ai", tone: "bg-sage-soft text-sage-ink" },
  run_finished: { icon: "done", tone: "bg-status-passed/10 text-status-passed" },
  step_notice: { icon: "info", tone: "bg-paper-sunken text-ink-muted" },
  secret_scrubbed: { icon: "secret", tone: "bg-status-waiting/15 text-status-waiting" },
  no_runner: { icon: "error", tone: "bg-status-failed/10 text-status-failed" },
  runner_problem: { icon: "error", tone: "bg-status-waiting/15 text-status-waiting" },
  pool_paused: { icon: "held", tone: "bg-paper-sunken text-ink-muted" },
  project_paused: { icon: "held", tone: "bg-paper-sunken text-ink-muted" },
};

/** An unknown notification type's icon. */
export const OTHER_NOTIFICATION_TYPE = {
  icon: "info",
  tone: "bg-paper-sunken text-ink-muted",
} as const;

/**
 * The inbox's notification type filters, each the notification types it shows; an item of another notification type
 * shows under All only.
 */
export const NOTIFICATION_TYPE_FILTERS = {
  task_held: { label: "Needs human", notificationTypes: ["task_held"] },
  gate_waiting: { label: "Questions", notificationTypes: ["gate_waiting"] },
  prs_ready: { label: "Reviews", notificationTypes: ["prs_ready"] },
  draft_saved: { label: "Drafts", notificationTypes: ["draft_saved"] },
  task_filed: { label: "Ideas", notificationTypes: ["task_filed"] },
  run_failed: { label: "Failures", notificationTypes: ["run_failed", "error"] },
} as const satisfies Record<string, { label: string; notificationTypes: readonly string[] }>;

export type NotificationTypeFilter = keyof typeof NOTIFICATION_TYPE_FILTERS;

/**
 * The notification types that only inform (`fact.core.enums.INFORMATIONAL_NOTIFICATION_TYPES`): read, they leave the
 * inbox. A failed run asks nothing: the scheduler retries a failure, and a hold asks what a person must do; a scrubbed
 * secret went out scrubbed, and rotating a real one happens outside fact; a task a run filed is news, triaged from the
 * Tasks tab.
 */
export const INFORMS: ReadonlySet<string> = new Set([
  "run_finished",
  "step_notice",
  "run_failed",
  "secret_scrubbed",
  "task_filed",
]);

/** Each notification type in a few words, for the pane's line of what is asked. */
export const NOTIFICATION_TYPE_LABELS: Record<string, string> = {
  gate_waiting: "Question",
  prs_ready: "Review",
  run_failed: "Run failed",
  error: "Error",
  task_held: "Needs human",
  task_filed: "Idea",
  draft_saved: "Draft saved",
  run_finished: "Run finished",
  step_notice: "Notice",
  secret_scrubbed: "Secret scrubbed",
  no_runner: "No runner",
  runner_problem: "Runner problem",
  pool_paused: "Pool paused",
  project_paused: "Project paused",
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

/**
 * What the item needs, in one muted line under the row's title, after its notification type
 * (`NOTIFICATION_TYPE_LABELS`).
 */
export function askOf(item: Notification): string {
  const body = lead(item.body);
  switch (item.notification_type) {
    case "gate_waiting":
      return body && body !== ASK_AT_GATE ? body : "waits for you";
    case "prs_ready": {
      const number = item.link ? PR_NUMBER.exec(item.link)?.[1] : undefined;
      return number ? `PR #${number} waits for your review` : "its PRs wait for your review";
    }
    case "task_held":
      // a run-less hold (a task a person does) says what it needs in its body
      return heldReason(item.title) ?? (body || "reschedule it, or mark it done");
    case "task_filed":
      return "a run filed it";
    default:
      return body || item.title;
  }
}

const GATE_KEY = ":gate:";

/** The gate a `gate_waiting` notification asks about, from its key `<run id>:gate:<gate id>`. */
export function gateOf(item: Notification): string | undefined {
  if (item.notification_type !== "gate_waiting" || !item.run_id) {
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
  return item.notification_type === "gate_waiting"
    ? item.body.replace(ASK_AT_GATE, "").trim()
    : item.body;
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
