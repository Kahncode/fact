import type { Schemas } from "@/api/client";
import { isDraftKey } from "@/lib/task-key";
import type { Status } from "@/lib/status";

// The Tasks tab's view and, in All tasks, its search and filters, kept in the URL (docs/spec/11-ui-and-notifications.md,
// Pages, refined: Tasks): `?view=all&closed=true&state=blocked&label=fact:ready&type=bug&priority=high&text=login`,
// `&planning_phase=draft` (New task's drafts) or `&planning_phase=idea` (issues labeled `fact:idea`).
// Queue (the default) is the whole queue, without filters. All tasks lists every task of fact's copy (the task mirror),
// open or closed, so the search and filters apply in the page. Finished (`?view=finished&type=bug`) lists the closed
// tasks, newest closed first, with the same search and filters (no state or order), applied by the API. Scheduled
// (`?view=scheduled`) lists the scheduled tasks.

type TaskState = Schemas["TaskState"];
type Task = Schemas["TaskOut"];

/** The open states; the Open / Closed toggle picks closed ones. */
export const TASK_STATES = [
  "ready",
  "running",
  "blocked",
  "planned",
  "needs_human",
] as const satisfies readonly TaskState[];
export const STATE_LABELS: Record<TaskState, string> = {
  ready: "ready",
  running: "running",
  blocked: "waiting",
  planned: "planned",
  needs_human: "needs you",
  closed: "closed",
};
/** The status a task state's dot shows. */
export const STATE_TONES: Record<TaskState, Status> = {
  ready: "passed",
  running: "running",
  blocked: "queued",
  planned: "queued",
  needs_human: "waiting",
  closed: "queued",
};

export const TASK_TYPES = ["feature", "bug", "chore"] as const;
/** Planning phases beside the tracker's work: drafts (New task's, `fact:<project>/draft-<n>`), ideas (`fact:idea`). */
export const PLANNING_PHASES = ["draft", "idea"] as const;
export const PLANNING_PHASE_LABELS: Record<(typeof PLANNING_PHASES)[number], string> = {
  draft: "Drafts",
  idea: "Ideas",
};
export const IDEA_LABEL = "fact:idea";
export const COMPLEXITIES = ["trivial", "standard", "complex"] as const;
/** Highest first, as the scheduler ranks them. */
export const PRIORITIES = ["urgent", "high", "medium", "low"] as const;
/** How All tasks orders its rows: by priority (the default), by key number newest or oldest first, or by title. */
export const TASK_SORTS = ["newest", "oldest", "title"] as const;
export const SORT_LABELS: Record<(typeof TASK_SORTS)[number] | "priority", string> = {
  priority: "Priority",
  newest: "Newest",
  oldest: "Oldest",
  title: "Title",
};

export interface TasksSearch {
  /** `scheduled`: the scheduled tasks; `all`: All tasks; `finished`: the closed tasks, newest closed first; the queue when omitted. */
  view?: "scheduled" | "all" | "finished" | undefined;
  /** All tasks shows the closed tasks instead of the open ones. */
  closed?: true | undefined;
  state?: (typeof TASK_STATES)[number] | undefined;
  /** One of the task's labels, case-insensitive. */
  label?: string | undefined;
  type?: (typeof TASK_TYPES)[number] | undefined;
  /** Only the drafts, or only the ideas. */
  planning_phase?: (typeof PLANNING_PHASES)[number] | undefined;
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
    state: oneOf(TASK_STATES, search.state),
    label: text(search.label),
    type: oneOf(TASK_TYPES, search.type),
    planning_phase: oneOf(PLANNING_PHASES, search.planning_phase),
    complexity: oneOf(COMPLEXITIES, search.complexity),
    priority: oneOf(PRIORITIES, search.priority),
    sort: oneOf(TASK_SORTS, search.sort),
    text: text(search.text),
  };
  return Object.fromEntries(Object.entries(parsed).filter(([, value]) => value !== undefined));
}

/** The filters set besides the view, the Open / Closed toggle and the sort: what "Clear filters" clears. */
export function hasFilters(search: TasksSearch): boolean {
  const { state, label, type, planning_phase: phase, complexity, priority, text: words } = search;
  return [state, label, type, phase, complexity, priority, words].some(
    (value) => value !== undefined,
  );
}

/** Whether the task passes every filter given, the Open / Closed toggle aside. */
export function matchesSearch(task: Task, search: TasksSearch): boolean {
  if (search.state && task.state !== search.state) return false;
  if (search.type && task.type !== search.type) return false;
  if (search.planning_phase === "draft" && !isDraftKey(task.key)) return false;
  if (
    search.planning_phase === "idea" &&
    !task.labels.some((each) => each.toLowerCase() === IDEA_LABEL)
  )
    return false;
  if (search.complexity && task.complexity !== search.complexity) return false;
  if (search.priority && task.priority !== search.priority) return false;
  const label = search.label?.toLowerCase();
  if (label && !task.labels.some((each) => each.toLowerCase() === label)) return false;
  const wanted = search.text?.toLowerCase();
  return !wanted || `${task.key}\n${task.title}`.toLowerCase().includes(wanted);
}

/** A priority's rank, highest first (0 for `urgent`), for sorting; unknown ones last. */
export function priorityRank(priority: string | null | undefined): number {
  const at = PRIORITIES.findIndex((known) => known === priority);
  return at === -1 ? PRIORITIES.length : at;
}

const collator = new Intl.Collator(undefined, { numeric: true });

/** The tasks in the search's order; ties keep the API's order (the queue's). */
export function sortTasks(tasks: readonly Task[], sort: TasksSearch["sort"]): Task[] {
  const indexed = tasks.map((task, index) => ({ task, index }));
  const by = {
    priority: (a: Task, b: Task) =>
      priorityRank(a.effective_priority ?? a.priority) -
      priorityRank(b.effective_priority ?? b.priority),
    newest: (a: Task, b: Task) => collator.compare(b.id, a.id),
    oldest: (a: Task, b: Task) => collator.compare(a.id, b.id),
    title: (a: Task, b: Task) => collator.compare(a.title, b.title),
  }[sort ?? "priority"];
  return indexed.sort((a, b) => by(a.task, b.task) || a.index - b.index).map(({ task }) => task);
}

/** What the task tracker's own search takes of the page's search (`GET /projects/{project}/tracker`). */
export function trackerSearch(search: TasksSearch) {
  const { text: words, state, type, complexity, priority } = search;
  return { text: words, state, type, complexity, priority };
}
