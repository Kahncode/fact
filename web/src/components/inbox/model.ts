import type { Schemas } from "@/api/client";
import { apiDate } from "@/lib/format";
import type { IconName } from "@/lib/icons";
import { priorityRank } from "@/lib/tasks-search";

// What the inbox reads from a notification and its run, apart from how it is shown
// (docs/spec/ui-inbox.md, Inbox).

export type Notification = Schemas["NotificationOut"];
/** The types only a project's problem has: no Inbox lists one (docs/spec/project-problems.md, Project problems). */
type ProblemType =
  | "no_runner"
  | "runner_problem"
  | "pool_paused"
  | "project_paused"
  | "budget_reached"
  | "sign_ins_differ"
  | "default_branch_red";
/** The types an Inbox lists; an item's own is any text, since an older row may hold one fact no longer has. */
export type NotificationType = Exclude<Schemas["NotificationType"], ProblemType>;
export type HumanNeed = Schemas["HumanNeed"];
export type RunDetail = Schemas["RunDetail"];
export type ProblemRow = Schemas["ProblemRow"];
type Task = Schemas["TaskOut"];

/** "2 more in the project", or nothing when it is the only one. */
export function othersOf({ more }: ProblemRow): string {
  return more > 0 ? `${String(more)} more in the project` : "";
}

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
  step_notice: { icon: "info", tone: "bg-paper-sunken text-ink-muted" },
  secret_scrubbed: { icon: "secret", tone: "bg-status-waiting/15 text-status-waiting" },
  budget_warning: { icon: "info", tone: "bg-status-waiting/15 text-status-waiting" },
};

type NoticeIcon = NonNullable<Schemas["NotificationCreate"]["icon"]>;

/** The icon a workflow may name for its own notification (`step_notice`): the design system's, by its public name. */
const NOTICE_ICONS: Record<NoticeIcon, IconName> = {
  info: "info",
  warning: "error",
  error: "failed",
  done: "done",
  pull_request: "pr",
  tasks: "tasks",
  idea: "idea",
  experiment: "improve",
  cost: "cost",
  time: "time",
  checks: "checks",
  secret: "secret",
};

/** A workflow's own notification by its severity: the tint always, the icon unless the workflow named one. */
const NOTICE_LOOKS: Record<Schemas["NotificationSeverity"], { icon: IconName; tone: string }> = {
  info: NOTIFICATION_TYPE_ICONS.step_notice,
  warning: { icon: "error", tone: "bg-status-waiting/15 text-status-waiting" },
  error: { icon: "failed", tone: "bg-status-failed/10 text-status-failed" },
};

function noticeLook({ severity, icon }: Looked): { icon: IconName; tone: string } {
  const look = severity === "warning" || severity === "error" ? severity : "info";
  const { icon: own, tone } = NOTICE_LOOKS[look];
  return {
    icon: icon && Object.hasOwn(NOTICE_ICONS, icon) ? NOTICE_ICONS[icon as NoticeIcon] : own,
    tone,
  };
}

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

/** What an item's look is read from; a workflow's own notification (`step_notice`) has a severity and an icon too. */
export type Looked = Pick<Notification, "notification_type" | "human_need" | "run_id"> &
  Partial<Pick<Notification, "severity" | "icon">>;

/** The item's icon, tint and name: its need's, else its notification type's. */
export function lookOf(item: Looked): {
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
    ...(notification_type === "step_notice"
      ? noticeLook(item)
      : NOTIFICATION_TYPE_ICONS[notification_type]),
    label: NOTIFICATION_TYPE_LABELS[notification_type],
  };
}

/**
 * The inbox's filters, each its name and its icon: first what waits on an answer (an action gate and a run-less hold
 * under Needs human action, a question and a hold after a run's end under Needs instruction, a review), then the rest by
 * severity. Each item is under exactly one (`filterOf`), so their counts add up to All's.
 */
export const NOTIFICATION_TYPE_FILTERS = {
  action: {
    label: NEED_LOOKS.action.label,
    icon: NEED_LOOKS.action.icon,
    empty: "Nothing needs your action",
  },
  instruction: {
    label: NEED_LOOKS.instruction.label,
    icon: NEED_LOOKS.instruction.icon,
    empty: "Nothing needs your instruction",
  },
  prs_ready: { label: "Reviews", icon: "pr" },
  error: { label: "Errors", icon: "failed" },
  warning: { label: "Warnings", icon: "error" },
  info: { label: "Info", icon: "info" },
} as const satisfies Record<string, { label: string; icon: IconName; empty?: string }>;

export type NotificationTypeFilter = keyof typeof NOTIFICATION_TYPE_FILTERS;

/** The one filter that shows the item: its need's, Reviews, else its severity's. */
export function filterOf(
  item: Pick<Notification, "notification_type" | "human_need" | "run_id" | "severity">,
): NotificationTypeFilter {
  const need = needOfItem(item);
  if (need) return need === "action" ? "action" : "instruction";
  if (item.notification_type === "prs_ready") return "prs_ready";
  return item.severity === "error" || item.severity === "warning" ? item.severity : "info";
}

/** The one filter that shows the row of a project with a problem to fix: its severity's. */
export function filterOfProblem({ severity }: ProblemRow): NotificationTypeFilter {
  return severity === "error" ? "error" : "warning";
}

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
  step_notice: "Notice",
  secret_scrubbed: "Secret scrubbed",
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
      return number ? `PR #${number} waits for your review` : "the PRs wait for your review";
    }
    case "task_held":
      // a run-less hold (a task a person does) says what it needs in its body
      return item.held_reason ?? (body || "reschedule it, or mark it done");
    case "task_filed":
      return "a run filed it";
    default:
      return body || item.title;
  }
}

/** A gate id's stage and attempt (`<stage>-<attempt>`), as the framework names gates. */
export function gateStage(gateId: string): { stage: string; attempt: number } | undefined {
  const match = /^(.+)-(\d+)$/.exec(gateId);
  return match?.[1] && match[2] ? { stage: match[1], attempt: Number(match[2]) } : undefined;
}
