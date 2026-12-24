import type { TaskFilters } from "@/api/task-list-queries";
import { CLOSED_STATUSES, FILTER_STATUSES, type TaskStatusName } from "@/lib/task-states";

// The Tasks tab's view and, in All tasks, its search and filters, kept in the URL (docs/spec/ui-tasks.md,
// Views: Tasks): `?view=all&state=needs_you&label=fact:ready&type=bug&priority=high&text=login`, `&closed=true`
// for the closed tasks. `state` is the Status filter, on the task's one state (`FILTER_STATUSES`, `@/lib/task-states`);
// `done` and `dropped` list closed tasks only, the others open ones. A closed planning session task (New task's,
// `fact:<project>/plan-<n>`, the record of its session) shows only under Done or Dropped.
// Queue (the default) is the whole queue, without filters. All tasks lists every task of fact's copy (the task mirror),
// open or closed; the API applies the search, the filters and the order (`listFilters`). Finished (`?view=finished&type=bug`) lists the closed
// tasks, newest closed first, with the same search and filters (no state or order), applied by the API. Scheduled
// (`?view=scheduled`) lists the scheduled tasks.

/** The Type filter's choices: the work types, and `human` for the tasks only a person can do. */
export const TASK_TYPES = ["feature", "bug", "chore", "human"] as const;
export const COMPLEXITIES = ["trivial", "standard", "complex"] as const;
/** Highest first, as the scheduler ranks them. */
export const PRIORITIES = ["urgent", "high", "medium", "low"] as const;
/** How All tasks orders its rows: by priority (the default), by key number newest or oldest first, title or runs' cost. */
export const TASK_SORTS = ["newest", "oldest", "title", "cost"] as const;
export const SORT_LABELS: Record<(typeof TASK_SORTS)[number] | "priority", string> = {
  priority: "Priority",
  newest: "Newest",
  oldest: "Oldest",
  title: "Title",
  cost: "Cost",
};

export interface TasksSearch {
  /** `scheduled`: the scheduled tasks; `all`: All tasks; `finished`: the closed tasks, newest closed first; the queue when omitted. */
  view?: "scheduled" | "all" | "finished" | undefined;
  /** All tasks shows the closed tasks instead of the open ones. */
  closed?: true | undefined;
  /** The Status filter: the task's one state. */
  state?: TaskStatusName | undefined;
  /** One of the task's labels, case-insensitive. */
  label?: string | undefined;
  type?: (typeof TASK_TYPES)[number] | undefined;
  complexity?: (typeof COMPLEXITIES)[number] | undefined;
  priority?: (typeof PRIORITIES)[number] | undefined;
  /** Priority when omitted. */
  sort?: (typeof TASK_SORTS)[number] | undefined;
  /** Case-insensitive, in the key or the title. */
  text?: string | undefined;
}

function oneOf<T extends string>(values: readonly T[], value: unknown): T | undefined {
  return values.find((known) => known === value);
}

/** The router parses search values as JSON, so a text of `12` arrives as a number. */
function text(value: unknown): string | undefined {
  const raw = typeof value === "number" ? String(value) : value;
  return typeof raw === "string" && raw.trim() !== "" ? raw.trim() : undefined;
}

/** Reads the URL's search into filters, dropping what is not a valid filter, so a hand-edited URL still loads. */
export function parseTasksSearch(search: Record<string, unknown>): TasksSearch {
  const parsed: TasksSearch = {
    view: oneOf(["scheduled", "all", "finished"] as const, search.view),
    closed: search.closed === true || search.closed === "true" ? true : undefined,
    state: oneOf(FILTER_STATUSES, search.state),
    label: text(search.label),
    type: oneOf(TASK_TYPES, search.type),
    complexity: oneOf(COMPLEXITIES, search.complexity),
    priority: oneOf(PRIORITIES, search.priority),
    sort: oneOf(TASK_SORTS, search.sort),
    text: text(search.text),
  };
  return Object.fromEntries(Object.entries(parsed).filter(([, value]) => value !== undefined));
}

/** The filters set besides the view, the Open / Closed toggle and the sort: what "Clear filters" clears. */
export function hasFilters(search: TasksSearch): boolean {
  const { state, label, type, complexity, priority, text: words } = search;
  return [state, label, type, complexity, priority, words].some((value) => value !== undefined);
}

/** Whether the search lists the closed tasks: the Open / Closed toggle, or a closed state (Done, Dropped) picked. */
export function showsClosed(search: TasksSearch): boolean {
  return (
    Boolean(search.closed) || (search.state !== undefined && CLOSED_STATUSES.includes(search.state))
  );
}

/** The search with the Status filter set to `state`: a closed state shows the closed tasks, an open one the open. */
export function withState(search: TasksSearch, state: TaskStatusName | undefined): TasksSearch {
  if (state === undefined) return { ...search, state };
  return { ...search, state, closed: CLOSED_STATUSES.includes(state) ? true : undefined };
}

/** A priority's rank, highest first (0 for `urgent`), for sorting; unknown ones last. */
export function priorityRank(priority: string | null | undefined): number {
  const at = PRIORITIES.findIndex((known) => known === priority);
  return at === -1 ? PRIORITIES.length : at;
}

/** Whether a priority stands out in a list: urgent and high. */
export function isHigh(priority: string | null | undefined): boolean {
  return priority === "urgent" || priority === "high";
}

/** The search as the API's list takes it: Finished's (`finished`) has no state nor order, newest closed first. */
export function listFilters(search: TasksSearch, finished = false): TaskFilters {
  const { text: words, label, type, complexity, priority, state, sort } = search;
  const closed = finished || showsClosed(search);
  const filters = {
    scope: closed ? ("closed" as const) : ("open" as const),
    text: words,
    label,
    type,
    complexity,
    priority,
    ...(!finished && { shown_state: state, sort: sort ?? ("priority" as const) }),
  };
  return Object.fromEntries(Object.entries(filters).filter(([, value]) => value !== undefined));
}

/** What the task tracker's own search takes of the page's search (`GET /projects/{project}/tracker`). */
export function trackerSearch(search: TasksSearch) {
  const { text: words, state, type, complexity, priority } = search;
  return { text: words, state, type, complexity, priority };
}
