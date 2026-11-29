import type { Schemas } from "@/api/client";
import { apiDate } from "@/lib/format";

// What the inbox reads from a notification and its run, apart from how it is shown
// (docs/spec/11-ui-and-notifications.md, Inbox).

export type Notification = Schemas["NotificationOut"];
export type RunDetail = Schemas["RunDetail"];

/** The background class of a notification's severity dot. */
export const SEVERITY_DOT: Record<string, string> = {
  error: "bg-status-failed",
  warning: "bg-status-waiting",
  info: "bg-status-running",
};

export type Day = "Today" | "This week" | "Older";
const DAYS: readonly Day[] = ["Today", "This week", "Older"];
const WEEK_DAYS = 7;

/** A run's notifications together; a notification without a run is a group of its own. */
export interface RunGroup {
  key: string;
  runId: string | null;
  items: Notification[];
}

export interface DaySection {
  day: Day;
  groups: RunGroup[];
}

function startOfDay(date: Date): number {
  return new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
}

/** Today, this week (the six days before today) or older, in the local time zone. */
export function dayOf(date: Date, now: Date): Day {
  const today = startOfDay(now);
  if (date.getTime() >= today) {
    return "Today";
  }
  const weekStart = new Date(today);
  weekStart.setDate(weekStart.getDate() - (WEEK_DAYS - 1));
  return date.getTime() >= weekStart.getTime() ? "This week" : "Older";
}

/**
 * Group the inbox by run, then by day: each run's notifications stay together, newest first, in the section of the
 * day of its newest one. `items` come newest first, as the API lists them, so the groups keep that order.
 */
export function groupInbox(items: readonly Notification[], now: Date): DaySection[] {
  const groups = new Map<string, RunGroup>();
  for (const item of items) {
    const key = item.run_id ? `run:${item.run_id}` : `notification:${String(item.id)}`;
    const group = groups.get(key) ?? { key, runId: item.run_id, items: [] };
    group.items.push(item);
    groups.set(key, group);
  }
  const sections = new Map<Day, RunGroup[]>();
  for (const group of groups.values()) {
    const newest = Math.max(...group.items.map((item) => apiDate(item.created_at).getTime()));
    const day = dayOf(new Date(newest), now);
    sections.set(day, [...(sections.get(day) ?? []), group]);
  }
  return DAYS.flatMap((day) => {
    const dayGroups = sections.get(day);
    return dayGroups ? [{ day, groups: dayGroups }] : [];
  });
}

/** The notifications in the order the list shows them, for `j`/`k`. */
export function shownOrder(sections: readonly DaySection[]): Notification[] {
  return sections.flatMap((section) => section.groups.flatMap((group) => group.items));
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

export interface PullRequest {
  repo: string;
  number: number;
  url: string;
}

function isPullRequest(value: unknown): value is PullRequest {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const pr = value as Record<string, unknown>;
  return typeof pr.repo === "string" && typeof pr.number === "number" && typeof pr.url === "string";
}

/** The PRs of a run's change set; outputs take any data, so a malformed one shows none. */
export function pullRequestsOf(run: RunDetail | undefined): PullRequest[] {
  return (run?.outputs ?? [])
    .filter((output) => output.kind === "change_set")
    .flatMap((output) => {
      const prs = output.data.prs;
      return Array.isArray(prs) ? prs.filter(isPullRequest) : [];
    });
}

export interface Issue {
  repo: string;
  number: number;
  url: string;
}

const ISSUE_KEY = /^gh:([^/\s]+\/[^#\s]+)#(\d+)$/;

/** The GitHub issue a task key names (`gh:owner/repo#12`); a file task (`task:...`) has none. */
export function issueOf(taskKey: string | undefined): Issue | undefined {
  const match = taskKey ? ISSUE_KEY.exec(taskKey) : null;
  if (!match?.[1] || !match[2]) {
    return undefined;
  }
  const repo = match[1];
  const number = Number(match[2]);
  return { repo, number, url: `https://github.com/${repo}/issues/${String(number)}` };
}
