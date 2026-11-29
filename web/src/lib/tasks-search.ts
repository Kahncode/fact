import type { Schemas } from "@/api/client";

// The Tasks page's search and filters, kept in the URL (docs/spec/11-ui-and-notifications.md, Pages, refined: Tasks):
// `?state=blocked&type=bug&complexity=standard&priority=high&text=login`. The list is fact's copy of the tasks (the
// task mirror), so they filter it in the page; the list holds only open tasks, so `closed` is no choice.

type TaskState = Schemas["TaskState"];
type Task = Schemas["TaskOut"];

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
  blocked: "blocked",
  planned: "planned",
  needs_human: "needs a person",
  closed: "closed",
};

export const TASK_TYPES = ["feature", "bug", "chore"] as const;
export const COMPLEXITIES = ["trivial", "standard", "complex"] as const;
/** Highest first, as the scheduler ranks them. */
export const PRIORITIES = ["urgent", "high", "medium", "low"] as const;

export interface TasksSearch {
  state?: (typeof TASK_STATES)[number] | undefined;
  type?: (typeof TASK_TYPES)[number] | undefined;
  complexity?: (typeof COMPLEXITIES)[number] | undefined;
  priority?: (typeof PRIORITIES)[number] | undefined;
  /** Case-insensitive, in the key or the title. */
  text?: string | undefined;
}

function oneOf<T extends string>(values: readonly T[], value: unknown): T | undefined {
  return values.find((known) => known === value);
}

/** Reads the URL's search into filters, dropping what is not a valid filter, so a hand-edited URL still loads. */
export function parseTasksSearch(search: Record<string, unknown>): TasksSearch {
  // The router parses search values as JSON, so a text of `12` arrives as a number.
  const raw = typeof search.text === "number" ? String(search.text) : search.text;
  const parsed: TasksSearch = {
    state: oneOf(TASK_STATES, search.state),
    type: oneOf(TASK_TYPES, search.type),
    complexity: oneOf(COMPLEXITIES, search.complexity),
    priority: oneOf(PRIORITIES, search.priority),
    text: typeof raw === "string" && raw.trim() !== "" ? raw.trim() : undefined,
  };
  return Object.fromEntries(Object.entries(parsed).filter(([, value]) => value !== undefined));
}

/** Whether the task passes every filter given. */
export function matchesSearch(task: Task, search: TasksSearch): boolean {
  if (search.state && task.state !== search.state) return false;
  if (search.type && task.type !== search.type) return false;
  if (search.complexity && task.complexity !== search.complexity) return false;
  if (search.priority && task.priority !== search.priority) return false;
  const text = search.text?.toLowerCase();
  return !text || `${task.key}\n${task.title}`.toLowerCase().includes(text);
}

/** A priority's rank, highest first (0 for `urgent`), for sorting; unknown ones last. */
export function priorityRank(priority: string | null | undefined): number {
  const at = PRIORITIES.findIndex((known) => known === priority);
  return at === -1 ? PRIORITIES.length : at;
}
