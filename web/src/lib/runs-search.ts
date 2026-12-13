import type { Schemas } from "@/api/client";
import type { paths } from "@/api/schema";
import { RANGE_LABELS, RANGES, rangeStart, type Range } from "@/lib/insights";

// The Runs page's filters and page, kept in the URL (docs/spec/11-ui-and-notifications.md, Pages, refined: Runs):
// `?status=running&outcome=failed&started_by=person&workflow=["standard"]&from=2026-11-01&to=2026-11-30&page=2`.
// Insights links add what it counted (Insights navigation, drill-down and numbers): its range or a UTC day, the
// workflow version, a stage reached and the attempts there, the failed stage, needed a person, how the change set
// merged, the bucket and the sort: `?workflow=standard&stage=checks&failed_stage=checks&range=30d`. Change
// sets merged per day links with `merged` (whether a person acted first), and then its range or day is the merge's.
// How long a run takes and What a run costs link a day with `ended_day` (the runs that ended that UTC day), cost per
// day with `cost_day` (the runs with a step in that day's cost); with either, the range counts that time too.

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

export const RUN_BUCKETS = [
  "auto_merged",
  "human_review",
  "other",
  "failed",
] as const satisfies readonly Schemas["Bucket"][];
export const RUN_MERGES = [
  "auto_merged",
  "human_review",
] as const satisfies readonly Schemas["Merge"][];
export const RUN_MERGED_BY = [
  "person",
  "no_person",
] as const satisfies readonly Schemas["MergedBy"][];
export const RUN_SORTS = ["cost", "duration"] as const satisfies readonly Schemas["RunSort"][];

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
  // What an Insights link carries (`INSIGHTS_KEYS`).
  /** The runs created in Insights' range: from its first UTC day. */
  range?: Range | undefined;
  /** The runs created on one UTC day, `YYYY-MM-DD`, as Insights' days count them. */
  day?: string | undefined;
  /** The workflow version, as Insights numbers it; only with one workflow. */
  version?: number | undefined;
  /** The runs that reached the stage; the attempts count there. */
  stage?: string | undefined;
  attempts?: number | undefined;
  min_attempts?: number | undefined;
  max_attempts?: number | undefined;
  failed_stage?: string | undefined;
  needed_person?: boolean | undefined;
  merge?: (typeof RUN_MERGES)[number] | undefined;
  bucket?: (typeof RUN_BUCKETS)[number] | undefined;
  /** The runs that ended on one UTC day, `YYYY-MM-DD`, as How long a run takes and What a run costs count them. */
  ended_day?: string | undefined;
  /** The runs with a step in one UTC day's cost, `YYYY-MM-DD`, as cost per day counts them. */
  cost_day?: string | undefined;
  /** Merged after a person acted, or with no one acting; `range` and `day` then count the merge's day. */
  merged?: (typeof RUN_MERGED_BY)[number] | undefined;
  /** The largest first; absent: in progress first, then the newest. */
  sort?: (typeof RUN_SORTS)[number] | undefined;
}

/** The filters only Insights links set: the Runs page shows them as its "From Insights" chips. */
export const INSIGHTS_KEYS = [
  "version",
  "range",
  "day",
  "ended_day",
  "cost_day",
  "stage",
  "attempts",
  "min_attempts",
  "max_attempts",
  "failed_stage",
  "needed_person",
  "merge",
  "bucket",
  "merged",
  "sort",
] as const satisfies readonly (keyof RunsSearch)[];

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

/** A whole number from 1 (the router parses `2` as a number, a hand-edited URL may quote it). */
function count(value: unknown): number | undefined {
  const parsed = typeof value === "string" && value.trim() !== "" ? Number(value) : value;
  return typeof parsed === "number" && Number.isInteger(parsed) && parsed >= 1 ? parsed : undefined;
}

function flag(value: unknown): boolean | undefined {
  if (value === true || value === "true") return true;
  if (value === false || value === "false") return false;
  return undefined;
}

function utcDay(value: unknown): string | undefined {
  if (typeof value !== "string" || !DAY.test(value)) return undefined;
  const date = new Date(`${value}T00:00:00Z`);
  return !Number.isNaN(date.getTime()) && date.toISOString().startsWith(value) ? value : undefined;
}

/** Reads the URL's search into filters, dropping what is not a valid filter, so a hand-edited URL still loads. */
export function parseRunsSearch(search: Record<string, unknown>): RunsSearch {
  const page = Number(search.page);
  const workflow = names(search.workflow);
  const stage = text(search.stage);
  const parsed: RunsSearch = {
    status: oneOf(RUN_STATUSES, search.status),
    outcome: oneOf(RUN_OUTCOMES, search.outcome),
    started_by: oneOf(STARTED_BY, search.started_by),
    workflow,
    from: day(search.from),
    to: day(search.to),
    page: Number.isInteger(page) && page > 1 ? page : undefined,
    range: oneOf(RANGES, search.range),
    day: utcDay(search.day),
    ended_day: utcDay(search.ended_day),
    cost_day: utcDay(search.cost_day),
    // A version is one workflow's, and attempts count at a stage: without them they mean nothing.
    version: workflow?.length === 1 ? count(search.version) : undefined,
    stage,
    attempts: stage ? count(search.attempts) : undefined,
    min_attempts: stage ? count(search.min_attempts) : undefined,
    max_attempts: stage ? count(search.max_attempts) : undefined,
    failed_stage: text(search.failed_stage),
    needed_person: flag(search.needed_person),
    merge: oneOf(RUN_MERGES, search.merge),
    bucket: oneOf(RUN_BUCKETS, search.bucket),
    merged: oneOf(RUN_MERGED_BY, search.merged),
    sort: oneOf(RUN_SORTS, search.sort),
  };
  // Only the filters set, so the URL carries no empty keys.
  return Object.fromEntries(Object.entries(parsed).filter(([, value]) => value !== undefined));
}

function localMidnight(value: string, addDays: number): number {
  const [year, month, date] = value.split("-").map(Number);
  return new Date(year ?? NaN, (month ?? NaN) - 1, (date ?? NaN) + addDays).getTime();
}

type RunsQuery = NonNullable<
  paths["/api/v1/projects/{project}/runs"]["get"]["parameters"]["query"]
>;

/** The later of two moments, as ISO strings. */
function later(a: string | null | undefined, b: string): string {
  return a && a > b ? a : b;
}

/** The earlier of two moments, as ISO strings. */
function earlier(a: string | null | undefined, b: string): string {
  return a && a < b ? a : b;
}

type Bounds = readonly [
  "since" | "merged_since" | "ended_since" | "cost_since",
  "until" | "merged_until" | "ended_until" | "cost_until",
];

const CREATED: Bounds = ["since", "until"];
const MERGED: Bounds = ["merged_since", "merged_until"];
const ENDED: Bounds = ["ended_since", "ended_until"];
const COST: Bounds = ["cost_since", "cost_until"];

/** Narrows the query's bounds `[since, until]` to one UTC day, `YYYY-MM-DD`. */
function narrowToDay(query: RunsQuery, [since, until]: Bounds, day: string): void {
  const start = new Date(`${day}T00:00:00Z`);
  query[since] = later(query[since], start.toISOString());
  start.setUTCDate(start.getUTCDate() + 1);
  query[until] = earlier(query[until], start.toISOString());
}

/**
 * The `GET /api/v1/projects/{project}/runs` query for a page: one row more than the page shows, which says whether
 * another follows. `from` and `to` are whole local days on the run's creation time; `range` and `day` are UTC days,
 * as Insights counts them (`range` from its first day to now), on the merge's time with `merged`; `ended_day` and
 * `cost_day` are UTC days on the run's end and its costed steps' ends, and `range` counts that time with them. Every
 * date filter narrows the others.
 */
export function runsQuery(search: RunsSearch, now: Date = new Date()): RunsQuery {
  const query: RunsQuery = {
    limit: PAGE_SIZE + 1,
    offset: ((search.page ?? 1) - 1) * PAGE_SIZE,
  };
  if (search.status) query.status = search.status;
  if (search.outcome) query.outcome = search.outcome;
  if (search.started_by) query.started_by = search.started_by;
  // Repeated `workflow_type`, matching any of them.
  if (search.workflow?.length) query.workflow_type = search.workflow;
  if (search.from) query.since = new Date(localMidnight(search.from, 0)).toISOString();
  if (search.to) query.until = new Date(localMidnight(search.to, 1)).toISOString();
  // Insights' day: on the run's creation, or with `merged` on its change set's merge; its range on the same time, or
  // on the time `ended_day` or `cost_day` counts.
  const created = search.merged ? MERGED : CREATED;
  const ranged = search.ended_day ? ENDED : search.cost_day ? COST : created;
  if (search.merged) query.merged_by = search.merged;
  if (search.range) {
    query[ranged[0]] = later(query[ranged[0]], rangeStart(search.range, now).toISOString());
  }
  if (search.day) narrowToDay(query, created, search.day);
  if (search.ended_day) narrowToDay(query, ENDED, search.ended_day);
  if (search.cost_day) narrowToDay(query, COST, search.cost_day);
  if (search.version !== undefined) query.version = search.version;
  if (search.stage !== undefined) query.stage = search.stage;
  if (search.attempts !== undefined) query.attempts = search.attempts;
  if (search.min_attempts !== undefined) query.min_attempts = search.min_attempts;
  if (search.max_attempts !== undefined) query.max_attempts = search.max_attempts;
  if (search.failed_stage !== undefined) query.failed_stage = search.failed_stage;
  if (search.needed_person !== undefined) query.needed_person = search.needed_person;
  if (search.merge !== undefined) query.merge = search.merge;
  if (search.bucket !== undefined) query.bucket = search.bucket;
  if (search.sort !== undefined) query.sort = search.sort;
  return query;
}

// The "From Insights" chips (`FromInsights`): the filters an Insights link set, named, each removable.

export type ChipKey = (typeof INSIGHTS_KEYS)[number] | "workflow";

const LABELS: Record<ChipKey, string> = {
  workflow: "Workflow",
  version: "Version",
  range: "Range",
  day: "Day",
  ended_day: "Ended on",
  cost_day: "Cost on",
  stage: "Stage",
  attempts: "Attempts",
  min_attempts: "Attempts at least",
  max_attempts: "Attempts at most",
  failed_stage: "Failed at stage",
  needed_person: "Needed a person",
  merge: "Merge",
  bucket: "Outcome",
  merged: "Merged",
  sort: "Sorted by",
};

const OUTCOMES: Record<string, string> = {
  auto_merged: "Auto merged",
  human_review: "Human review",
  other: "Other",
  failed: "Failed",
  cost: "Cost",
  duration: "Duration",
  person: "Human action",
  no_person: "No human action",
};

export interface InsightsChip {
  key: ChipKey;
  label: string;
  value: string;
}

function shown(key: ChipKey, search: RunsSearch): string | undefined {
  const value = search[key];
  if (value === undefined) return undefined;
  if (Array.isArray(value)) return value.join(", ");
  if (key === "version") return `v${String(value)}`;
  if (key === "range" && search.range) return RANGE_LABELS[search.range];
  if (typeof value === "boolean") return value ? "Yes" : "No";
  return OUTCOMES[String(value)] ?? String(value);
}

/** The chips of the filters an Insights link set, in its order; none when it set none (the workflow alone is none). */
export function insightsChips(search: RunsSearch): InsightsChip[] {
  if (!INSIGHTS_KEYS.some((key) => search[key] !== undefined)) return [];
  return (["workflow", ...INSIGHTS_KEYS] as const).flatMap((key) => {
    const value = shown(key, search);
    return value === undefined ? [] : [{ key, label: LABELS[key], value }];
  });
}

/** The search without the chip's filter, and what has no meaning without it (attempts need a stage, a version a workflow). */
export function withoutChip(search: RunsSearch, key: ChipKey): RunsSearch {
  const dropped: (keyof RunsSearch)[] = [key, "page"];
  if (key === "stage") dropped.push("attempts", "min_attempts", "max_attempts");
  if (key === "workflow") dropped.push("version");
  return Object.fromEntries(
    Object.entries(search).filter(([name]) => !dropped.includes(name as keyof RunsSearch)),
  );
}
