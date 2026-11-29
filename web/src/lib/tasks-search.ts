import type { Schemas } from "@/api/client";

// The Tasks page's filters, kept in the URL (docs/spec/11-ui-and-notifications.md, Pages, refined: Tasks):
// `?state=blocked&type=bug&text=login`. The API filters; the list holds only open tasks, so `closed` is no choice.

type TaskState = Schemas["TaskState"];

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

export interface TasksSearch {
  state?: (typeof TASK_STATES)[number] | undefined;
  type?: (typeof TASK_TYPES)[number] | undefined;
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
    text: typeof raw === "string" && raw.trim() !== "" ? raw.trim() : undefined,
  };
  return Object.fromEntries(Object.entries(parsed).filter(([, value]) => value !== undefined));
}
