import type { Schemas } from "@/api/client";
import { formatDuration, formatUsd } from "@/lib/format";

// The Insights tab's model (docs/spec/ui-insights.md, Insights): the time range and the view in the URL
// (`?range=7d&workflow=standard&version=2`), the buckets of the runs-per-day and change-sets-merged-per-day charts, and
// the numbers each stage shows.

type DayRuns = Schemas["DayRuns"];
type DayMerges = Schemas["DayMerges"];
type StageInsight = Schemas["StageInsight"];
type AttemptRuns = Schemas["AttemptRuns"];

export const RANGES = ["7d", "30d", "90d"] as const;
export type Range = (typeof RANGES)[number];
export const DEFAULT_RANGE: Range = "30d";

export const RANGE_LABELS: Record<Range, string> = {
  "7d": "7 days",
  "30d": "30 days",
  "90d": "90 days",
};

const RANGE_DAYS: Record<Range, number> = { "7d": 7, "30d": 30, "90d": 90 };

export interface InsightsSearch {
  /** Absent for the default range. */
  range?: Range | undefined;
  /** The workflow type whose view is open; absent for the project view. */
  workflow?: string | undefined;
  /** The workflow version picked on its dashboard (`?version=<n>`); absent for every version. */
  version?: number | undefined;
  /** The stage whose panel is open on its dashboard; absent for none. */
  stage?: string | undefined;
}

export function parseInsightsSearch(search: Record<string, unknown>): InsightsSearch {
  const range = RANGES.find((known) => known === search.range);
  const workflow =
    typeof search.workflow === "string" && search.workflow ? search.workflow : undefined;
  const version = Number(search.version);
  const stage = typeof search.stage === "string" && search.stage ? search.stage : undefined;
  return {
    ...(range && range !== DEFAULT_RANGE && { range }),
    ...(workflow && { workflow }),
    ...(workflow && Number.isInteger(version) && version > 0 && { version }),
    ...(workflow && stage && { stage }),
  };
}

/** The range's start: the UTC midnight that makes the window its number of whole UTC days, today included. */
export function rangeStart(range: Range, now: Date): Date {
  const start = new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), now.getUTCDate()));
  start.setUTCDate(start.getUTCDate() - (RANGE_DAYS[range] - 1));
  return start;
}

/** One stacked bucket of a per-day chart: a count field of its days, named and colored (`--chart-*`). */
export interface Bucket<K extends string> {
  key: K;
  label: string;
  fill: string;
  swatch: string;
}

/** A per-day chart's day: its UTC date and a count per bucket. */
export type Day<K extends string> = { day: string } & Record<K, number>;

/** How runs ended, bottom of the stack first; each color is at its own lightness. */
export const BUCKETS = [
  {
    key: "auto_merged",
    label: "Auto merged",
    fill: "fill-chart-auto-merged",
    swatch: "bg-chart-auto-merged",
  },
  {
    key: "human_review",
    label: "Human review",
    fill: "fill-chart-human-review",
    swatch: "bg-chart-human-review",
  },
  { key: "other", label: "Other", fill: "fill-chart-other", swatch: "bg-chart-other" },
  { key: "failed", label: "Failed", fill: "fill-chart-failed", swatch: "bg-chart-failed" },
] as const satisfies readonly Bucket<keyof Omit<DayRuns, "day">>[];

/** Merged PRs by whether a person acted on their run first, in the colors of the runs' merged buckets. */
export const MERGE_BUCKETS = [
  {
    key: "no_person",
    label: "No human action",
    fill: "fill-chart-auto-merged",
    swatch: "bg-chart-auto-merged",
  },
  {
    key: "needed_person",
    label: "Human action",
    fill: "fill-chart-human-review",
    swatch: "bg-chart-human-review",
  },
] as const satisfies readonly Bucket<keyof Omit<DayMerges, "day">>[];

export function dayTotal<K extends string>(day: Day<K>, buckets: readonly Bucket<K>[]): number {
  return buckets.reduce((sum, bucket) => sum + day[bucket.key], 0);
}

/** The y axis' top: the busiest day rounded up to an even number, so the middle gridline is whole. */
export function axisTop<K extends string>(
  days: readonly Day<K>[],
  buckets: readonly Bucket<K>[],
): number {
  const busiest = Math.max(0, ...days.map((day) => dayTotal(day, buckets)));
  return Math.max(2, busiest + (busiest % 2));
}

const percent = new Intl.NumberFormat("en-US", { style: "percent", maximumFractionDigits: 0 });

/** "42%", or "—" for a share with nothing to count. */
export function formatShare(share: number | null | undefined): string {
  return share === null || share === undefined ? "—" : percent.format(share);
}

/** A stage's failure rate: the runs that failed there over the runs that reached it. */
export function failureRate(stage: StageInsight): number | null {
  return stage.runs ? stage.failed_runs / stage.runs : null;
}

/** A stage's share of the cost and of the machine time of every stage in the response (the picked version's). */
export function workflowShares(
  stage: StageInsight,
  stages: readonly StageInsight[],
): { cost: number | null; time: number | null } {
  const cost = stages.reduce((sum, each) => sum + Number(each.cost_usd), 0);
  const time = stages.reduce((sum, each) => sum + each.machine_seconds, 0);
  return {
    cost: cost > 0 ? Number(stage.cost_usd) / cost : null,
    time: time > 0 ? stage.machine_seconds / time : null,
  };
}

/** A known cost, marked when some steps reported none (their cost is unknown, never 0). */
export function formatCost(usd: string, unknownSteps: number): string {
  return unknownSteps > 0 ? `${formatUsd(usd)}+` : formatUsd(usd);
}

const decimal = new Intl.NumberFormat("en-US", { maximumFractionDigits: 1 });

/** A stage's attempts per run that reached it, "1.5"; "—" when no run reached it. */
export function attemptsPerRun(stage: StageInsight): string {
  return stage.runs ? decimal.format(stage.attempts / stage.runs) : "—";
}

/** "1.5" with at most one decimal; "—" for nothing to count. */
export function formatDecimal(value: number | null | undefined): string {
  return value === null || value === undefined ? "—" : decimal.format(value);
}

/** The lines a stage's node shows in the workflow's graph: its average time per run and its attempts per run. */
export function stageLines(stage: StageInsight): string[] {
  return [
    `${formatDuration(stage.machine_seconds_per_run)} per run`,
    `${attemptsPerRun(stage)} ${stage.attempts === stage.runs ? "attempt" : "attempts"} per run`,
  ];
}

/** How many runs needed a stage once, twice, three times, four or more: one hue from light to dark. */
export const ATTEMPT_BUCKETS: { key: keyof AttemptRuns; label: string; swatch: string }[] = [
  { key: "once", label: "Once", swatch: "bg-sage/35" },
  { key: "twice", label: "Twice", swatch: "bg-sage/65" },
  { key: "three_times", label: "Three times", swatch: "bg-sage" },
  { key: "four_or_more", label: "Four or more", swatch: "bg-sage-ink" },
];
