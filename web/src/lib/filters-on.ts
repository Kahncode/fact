import type { ProjectsSearch } from "@/lib/projects-search";
import { PROJECT_STATE_LABELS } from "@/lib/projects-search";
import type { RunsSearch } from "@/lib/runs-search";
import { CLOSED_STATUSES, STATUS_LABELS } from "@/lib/task-states";
import type { TasksSearch } from "@/lib/tasks-search";

// The filters a page's search (its URL) sets, as the chips above its list on a narrow window show them
// (`FilterChips`): each named, with the search that is left once it is removed.

export interface FilterOn<S> {
  label: string;
  value: string;
  /** The search without it. */
  without: S;
}

type Named<S> = readonly (readonly [key: keyof S, label: string])[];

function named<S extends object>(
  search: S,
  keys: Named<S>,
  show: (value: unknown) => string,
): FilterOn<S>[] {
  return keys.flatMap(([key, label]) => {
    const value = search[key];
    if (value === undefined) return [];
    return [{ label, value: show(value), without: { ...search, [key]: undefined } }];
  });
}

const TASK_FILTERS: Named<TasksSearch> = [
  ["label", "Label"],
  ["type", "Type"],
  ["complexity", "Complexity"],
  ["priority", "Priority"],
];

/** The Tasks tab's: its search text has its own field, and Finished (`finished`) has no state. */
export function tasksFiltersOn(search: TasksSearch, finished = false): FilterOn<TasksSearch>[] {
  const on = named(search, TASK_FILTERS, String);
  if (finished) return on;
  const { state } = search;
  // a closed state lists the closed tasks by itself, so the two are one filter and go together
  if (state && CLOSED_STATUSES.includes(state)) {
    const without = { ...search, state: undefined, closed: undefined };
    return [{ label: "Status", value: STATUS_LABELS[state], without }, ...on];
  }
  const status = named(search, [["state", "Status"]], () => (state ? STATUS_LABELS[state] : ""));
  const shown = named(search, [["closed", "Show"]], () => "Closed");
  return [...shown, ...status, ...on];
}

const RUN_FILTERS: Named<RunsSearch> = [
  ["status", "Status"],
  ["outcome", "Outcome"],
  ["started_by", "Started by"],
  ["workflow", "Workflow"],
  ["from", "From"],
  ["to", "To"],
];

/** The Runs page's own; those an Insights link set are its From Insights chips (`insightsChips`). */
export function runsFiltersOn(search: RunsSearch): FilterOn<RunsSearch>[] {
  return named(search, RUN_FILTERS, (value) =>
    Array.isArray(value) ? value.join(", ") : String(value).replace(/_/g, " "),
  );
}

/** The Projects page's. */
export function projectsFiltersOn(search: ProjectsSearch): FilterOn<ProjectsSearch>[] {
  const { state } = search;
  return named(search, [["state", "State"]], () => (state ? PROJECT_STATE_LABELS[state] : ""));
}
