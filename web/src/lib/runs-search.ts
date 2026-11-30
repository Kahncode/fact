import type { Schemas } from "@/api/client";
import type { paths } from "@/api/schema";

// The Runs page's filters and page, kept in the URL (docs/spec/11-ui-and-notifications.md, Pages, refined: Runs):
// `?status=running&outcome=failed&started_by=person&workflow=["standard"]&from=2026-11-01&to=2026-11-30&page=2`.

export const RUN_STATUSES = ["queued", "running", "waiting", "finished"] as const;
export const RUN_OUTCOMES = [
  "succeeded",
  "nothing_to_do",
  "failed",
  "needs_human",
  "stopped",
] as const satisfies readonly Schemas["RunOutcome"][];
export const STARTED_BY = [
  "person",
  "scheduler",
] as const satisfies readonly Schemas["StartedBy"][];

export const PAGE_SIZE = 50;

export interface RunsSearch {
  status?: (typeof RUN_STATUSES)[number] | undefined;
  outcome?: (typeof RUN_OUTCOMES)[number] | undefined;
  started_by?: (typeof STARTED_BY)[number] | undefined;
  /** The workflow types shown, sorted; absent: every workflow. */
  workflow?: string[] | undefined;
  /** The first day shown, `YYYY-MM-DD` in the local time zone. */
  from?: string | undefined;
  /** The last day shown, included. */
  to?: string | undefined;
  /** 1-based; absent on the first page. */
  page?: number | undefined;
}

const DAY = /^\d{4}-\d{2}-\d{2}$/;

function oneOf<T extends string>(values: readonly T[], value: unknown): T | undefined {
  return values.find((known) => known === value);
}

function text(value: unknown): string | undefined {
  // The router parses search values as JSON, so a workflow named `2` arrives as a number.
  const raw = typeof value === "number" ? String(value) : value;
  return typeof raw === "string" && raw.trim() !== "" ? raw.trim() : undefined;
}

/** One workflow name or a list of them (a hand-edited URL may carry either), sorted and without repeats. */
function names(value: unknown): string[] | undefined {
  const list = Array.isArray(value) ? value : [value];
  const found = new Set(list.map(text).filter((name) => name !== undefined));
  return found.size > 0 ? [...found].sort() : undefined;
}

function day(value: unknown): string | undefined {
  if (typeof value !== "string" || !DAY.test(value)) return undefined;
  const date = new Date(localMidnight(value, 0));
  const [year, month, dayOfMonth] = value.split("-").map(Number);
  // `Date` rolls an impossible day over (`2026-02-30` is March 2nd): keep only a real one.
  const real =
    date.getFullYear() === year && date.getMonth() + 1 === month && date.getDate() === dayOfMonth;
  return real ? value : undefined;
}

/** Reads the URL's search into filters, dropping what is not a valid filter, so a hand-edited URL still loads. */
export function parseRunsSearch(search: Record<string, unknown>): RunsSearch {
  const page = Number(search.page);
  const parsed: RunsSearch = {
    status: oneOf(RUN_STATUSES, search.status),
    outcome: oneOf(RUN_OUTCOMES, search.outcome),
    started_by: oneOf(STARTED_BY, search.started_by),
    workflow: names(search.workflow),
    from: day(search.from),
    to: day(search.to),
    page: Number.isInteger(page) && page > 1 ? page : undefined,
  };
  // Only the filters set, so the URL carries no empty keys.
  return Object.fromEntries(Object.entries(parsed).filter(([, value]) => value !== undefined));
}

function localMidnight(value: string, addDays: number): number {
  const [year, month, date] = value.split("-").map(Number);
  return new Date(year ?? NaN, (month ?? NaN) - 1, (date ?? NaN) + addDays).getTime();
}

type RunsQuery = NonNullable<paths["/api/v1/runs"]["get"]["parameters"]["query"]>;

/**
 * The `GET /api/v1/runs` query for a page: one row more than the page shows, which says whether another follows
 * (the API returns no total). `from` and `to` are whole local days on the run's creation time.
 */
export function runsQuery(search: RunsSearch, project: string | undefined): RunsQuery {
  const query: RunsQuery = {
    limit: PAGE_SIZE + 1,
    offset: ((search.page ?? 1) - 1) * PAGE_SIZE,
  };
  if (project) query.project = project;
  if (search.status) query.status = search.status;
  if (search.outcome) query.outcome = search.outcome;
  if (search.started_by) query.started_by = search.started_by;
  // The API filters on one workflow; several are one query each, merged (`@/components/runs/use-runs`).
  const [only, ...more] = search.workflow ?? [];
  if (only && more.length === 0) query.workflow_type = only;
  if (search.from) query.since = new Date(localMidnight(search.from, 0)).toISOString();
  if (search.to) query.until = new Date(localMidnight(search.to, 1)).toISOString();
  return query;
}
