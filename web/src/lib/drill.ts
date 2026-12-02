import type { Range } from "@/lib/insights";
import type { RunsSearch } from "@/lib/runs-search";

// Where an Insights count leads (docs/spec/11-ui-and-notifications.md, Insights navigation, drill-down and numbers):
// the project's Runs page filtered to the runs it counted, so the Runs total is the number clicked.

/** What a count filters on beside its workflow, version and range: the Runs filters an Insights link may set. */
export type DrillFilter = Pick<
  RunsSearch,
  | "day"
  | "stage"
  | "attempts"
  | "min_attempts"
  | "max_attempts"
  | "failed_stage"
  | "needed_person"
  | "merge"
  | "bucket"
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
