import type { Range } from "@/lib/insights";
import type { RunsSearch } from "@/lib/runs-search";

// Where an Insights count leads (docs/spec/ui-insights.md, Insights navigation, drill-down and numbers):
// the project's Runs page filtered to the runs it counted, so the Runs total is the number clicked.

/** What a count filters on beside its workflow, version and range: the Runs filters an Insights link may set. */
export type DrillFilter = Pick<
  RunsSearch,
  | "day"
  | "ended_day"
  | "cost_day"
  | "range_time"
  | "stage"
  | "attempts"
  | "min_attempts"
  | "max_attempts"
  | "failed_stage"
  | "needed_person"
  | "merge"
  | "bucket"
  | "merged"
  | "sort"
>;

export interface Drill {
  /** The workflow whose dashboard counted it; absent on the overview. */
  workflow?: string | undefined;
  /** The workflow version picked; only with a workflow. */
  version?: number | undefined;
  /** The range the count covers. */
  range: Range;
  filter?: DrillFilter | undefined;
}

/** Where a dashboard's counts lead: its project, workflow, version and range; each count adds its own filter. */
export type DrillScope = Omit<Drill, "filter"> & { project: string };

/** One count's link: its dashboard's scope and its filter (`DrillLink`'s props). */
export type DrillTarget = DrillScope & { filter?: DrillFilter | undefined };

/** The count's link in its dashboard's scope, or none when the dashboard links nowhere (Home's tiles, a panel's chart). */
export function drillTo(
  scope: DrillScope | undefined,
  filter: DrillFilter,
): DrillTarget | undefined {
  return scope && { ...scope, filter };
}

/** The Runs page's search for a count: its workflow and version, its range, and its filter. */
export function drillSearch({ workflow, version, range, filter = {} }: Drill): RunsSearch {
  const search: RunsSearch = {
    ...(workflow && { workflow: [workflow] }),
    ...(workflow && version !== undefined && { version }),
    range,
    ...filter,
  };
  return Object.fromEntries(Object.entries(search).filter(([, value]) => value !== undefined));
}
