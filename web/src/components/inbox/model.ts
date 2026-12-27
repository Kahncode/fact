import type { Schemas } from "@/api/client";
import { apiDate } from "@/lib/format";
import { heldReason } from "@/lib/holds";
import type { IconName } from "@/lib/icons";
import { priorityRank } from "@/lib/tasks-search";

// What the inbox reads from a notification and its run, apart from how it is shown
// (docs/spec/ui-inbox.md, Inbox).

export type Notification = Schemas["NotificationOut"];
/** The types fact sends; an item's own is any text, since an older row may hold one fact no longer has. */
export type NotificationType = Schemas["NotificationType"];
export type HumanNeed = Schemas["HumanNeed"];
export type RunDetail = Schemas["RunDetail"];
type Task = Schemas["TaskOut"];

/**
 * Each notification type's icon and tint (`NotificationTypeIcon`): what the item is, at a glance, wherever an item
 * shows.
 */
export const NOTIFICATION_TYPE_ICONS: Record<NotificationType, { icon: IconName; tone: string }> = {
  gate_waiting: { icon: "gate", tone: "bg-status-waiting/15 text-status-waiting" },
  prs_ready: { icon: "pr", tone: "bg-pr-open/15 text-pr-open" },
  deployment_approval: { icon: "needsHuman", tone: "bg-status-waiting/15 text-status-waiting" },
  run_failed: { icon: "failed", tone: "bg-status-failed/10 text-status-failed" },
  error: { icon: "error", tone: "bg-status-failed/10 text-status-failed" },
  task_held: { icon: "needsHuman", tone: "bg-status-waiting/15 text-status-waiting" },
  chat_open: { icon: "ai", tone: "bg-status-waiting/15 text-status-waiting" },
  task_filed: { icon: "planned", tone: "bg-sage-soft text-sage-ink" },
  draft_saved: { icon: "ai", tone: "bg-sage-soft text-sage-ink" },
  run_finished: { icon: "done", tone: "bg-status-passed/10 text-status-passed" },
  step_notice: { icon: "info", tone: "bg-paper-sunken text-ink-muted" },
  secret_scrubbed: { icon: "secret", tone: "bg-status-waiting/15 text-status-waiting" },
  no_runner: { icon: "error", tone: "bg-status-failed/10 text-status-failed" },
  runner_problem: { icon: "error", tone: "bg-status-waiting/15 text-status-waiting" },
  pool_paused: { icon: "held", tone: "bg-paper-sunken text-ink-muted" },
  project_paused: { icon: "held", tone: "bg-paper-sunken text-ink-muted" },
  default_branch_red: { icon: "failed", tone: "bg-status-waiting/15 text-status-waiting" },
  budget_reached: { icon: "held", tone: "bg-status-waiting/15 text-status-waiting" },
  budget_warning: { icon: "info", tone: "bg-status-waiting/15 text-status-waiting" },
};

/** An unknown notification type's icon. */
export const OTHER_NOTIFICATION_TYPE = {
  icon: "info",
  tone: "bg-paper-sunken text-ink-muted",
} as const;

/**
 * The two needs of whatever waits on a person (docs/spec/ui-inbox.md, Inbox): their icon, tint and
 * name, which an item needing one shows instead of its notification type's.
 */
export const NEED_LOOKS: Record<HumanNeed, { icon: IconName; tone: string; label: string }> = {
  action: {
    icon: "needsHuman",
    tone: "bg-status-waiting/15 text-status-waiting",
    label: "Needs human action",
  },
  instruction: {
    icon: "question",
    tone: "bg-status-waiting/15 text-status-waiting",
    label: "Needs instruction",
  },
  retry: {
    icon: "question",
    tone: "bg-status-waiting/15 text-status-waiting",
    label: "Needs instruction",
  },
};

/**
 * What the item waits on a person for: its need as the API says it (a gate's `human_need`, a held task's from what held
 * it); without one, a gate (a project's own) waits on a decision, an instruction, and a hold needs an
 * action unless a run's end made it (as the API reads it, `fact.api.human_needs`).
 */
export function needOfItem(
  item: Pick<Notification, "notification_type" | "human_need" | "run_id">,
): HumanNeed | undefined {
  if (item.human_need) return item.human_need;
  if (item.notification_type === "deployment_approval") return "action";
  if (item.notification_type === "gate_waiting") return "instruction";
  if (item.notification_type === "task_held") return item.run_id ? "instruction" : "action";
  return undefined;
}

function isKnownType(notificationType: string): notificationType is NotificationType {
  return Object.hasOwn(NOTIFICATION_TYPE_ICONS, notificationType);
}

/** The item's icon, tint and name: its need's, else its notification type's. */
export function lookOf(item: Pick<Notification, "notification_type" | "human_need" | "run_id">): {
  icon: IconName;
  tone: string;
  label: string;
} {
  const need = needOfItem(item);
  if (need) return NEED_LOOKS[need];
  const { notification_type } = item;
  if (!isKnownType(notification_type)) {
    return { ...OTHER_NOTIFICATION_TYPE, label: notification_type };
  }
  return {
    ...NOTIFICATION_TYPE_ICONS[notification_type],
    label: NOTIFICATION_TYPE_LABELS[notification_type],
  };
}

function ofTypes(...notificationTypes: NotificationType[]) {
  const shown: ReadonlySet<string> = new Set(notificationTypes);
  return (item: Notification) => shown.has(item.notification_type);
}

/**
 * The inbox's filters, each its name, its icon and the items it shows: the two needs first (an action gate and a run-less
 * hold under Needs human action, a question and a hold after a run's end under Needs instruction), then notification
 * types; an item none matches shows under All only.
 */
export const NOTIFICATION_TYPE_FILTERS = {
  action: {
    label: NEED_LOOKS.action.label,
    icon: NEED_LOOKS.action.icon,
    empty: "Nothing needs your action",
    matches: (item: Notification) => needOfItem(item) === "action",
  },
  instruction: {
    label: NEED_LOOKS.instruction.label,
    icon: NEED_LOOKS.instruction.icon,
    empty: "Nothing needs your instruction",
    matches: (item: Notification) => ["instruction", "retry"].includes(needOfItem(item) ?? ""),
  },
  prs_ready: { label: "Reviews", icon: "pr", matches: ofTypes("prs_ready") },
  task_filed: { label: "Ideas", icon: "planned", matches: ofTypes("task_filed") },
  run_failed: { label: "Failures", icon: "failed", matches: ofTypes("run_failed", "error") },
} as const satisfies Record<
  string,
  { label: string; icon: IconName; empty?: string; matches: (item: Notification) => boolean }
>;

export type NotificationTypeFilter = keyof typeof NOTIFICATION_TYPE_FILTERS;

/**
 * The notification types that only inform (`fact.core.enums.INFORMATIONAL_NOTIFICATION_TYPES`): read, they leave the
 * inbox. A failed run asks nothing: the scheduler retries a failure, and a hold asks what a person must do; a scrubbed
 * secret went out scrubbed, and rotating a real one happens outside fact; a task a run filed is news, triaged from the
 * Tasks tab.
 */
export const INFORMS: ReadonlySet<string> = new Set<NotificationType>([
  "run_finished",
  "step_notice",
  "run_failed",
  "secret_scrubbed",
  "task_filed",
  "budget_warning",
]);

/** Each notification type in a few words, for the pane's line of what is asked. */
export const NOTIFICATION_TYPE_LABELS: Record<NotificationType, string> = {
  gate_waiting: "Gate",
  prs_ready: "Review",
  deployment_approval: "Deployment approval",
  run_failed: "Run failed",
  error: "Error",
  task_held: "Held",
  chat_open: "Chat open",
  task_filed: "Idea",
  draft_saved: "Draft saved",
  run_finished: "Run finished",
  step_notice: "Notice",
  secret_scrubbed: "Secret scrubbed",
  no_runner: "No runner",
  runner_problem: "Runner problem",
  pool_paused: "Pool paused",
  project_paused: "Project paused",
  default_branch_red: "Default branch red",
  budget_reached: "Budget reached",
  budget_warning: "Budget warning",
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
 * The rows in the sort's order: by their task's priority, then newest first;
 * or newest first. A row whose task the mirror does not hold (a factory item) ranks after every priority.
 */
export function sortRows(
  rows: readonly InboxRow[],
  sort: InboxSort,
  taskOf: (row: InboxRow) => Task | undefined,
): InboxRow[] {
  const rank = (row: InboxRow) => {
    const task = taskOf(row);
    return task ? priorityRank(task.priority) : Infinity;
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

/** What the item needs, in one muted line under the row's title, after its need or notification type (`lookOf`). */
export function askOf(item: Notification): string {
  const body = lead(item.body);
  switch (item.notification_type) {
    case "gate_waiting":
      return body || "waits for you";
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
