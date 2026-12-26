import type { Schemas } from "@/api/client";
import { shortVersion } from "@/lib/improve";

// A benchmark task's history (docs/spec/benchmarks.md, The Benchmarks view), from the API's points: what changed before
// each version of what it runs, numbered as its charts mark them, and the comparisons of an experiment's variants. The
// UI never says "point": it says what changed, and shows the runs that followed.

type Point = Schemas["PointOut"];

/** One thing that changed: its words, and the `.fact/` version it came with, if it is the workflow. */
export interface HistoryChange {
  label: string;
  version?: string;
}

/** One line of the history: a version's runs, what changed before them and what they are compared with. */
export interface HistoryEntry {
  point: Point;
  /** Its number on the charts and in the history; none for the first runs. */
  number: number | undefined;
  changes: HistoryChange[];
  before: Point | undefined;
}

/** The values of `now` that `before` had not; none while either is not known yet (no run has reported). */
function added(before: readonly string[], now: readonly string[]): string[] {
  if (before.length === 0) return [];
  return [...new Set(now)].filter((value) => !before.includes(value)).sort();
}

function harnesses(point: Point): string[] {
  return (point.runtime_versions ?? []).flatMap(({ harness, harness_version: version }) =>
    harness && version ? [`${harness} ${version}`] : [],
  );
}

function models(point: Point): string[] {
  return (point.runtime_versions ?? []).flatMap(({ served_model: model }) =>
    model ? [model] : [],
  );
}

/** Everything that changed from `before` to `point`; the same versions run again say so. */
export function changesOf(before: Point | undefined, point: Point): HistoryChange[] {
  if (!before) return [{ label: "First runs" }];
  const changes: HistoryChange[] = [];
  if (point.config_version !== before.config_version) {
    changes.push({ label: "Workflow changed", version: shortVersion(point.config_version) });
  }
  if (point.fact_version !== before.fact_version) {
    changes.push({ label: `fact ${point.fact_version}` });
  }
  for (const label of added(harnesses(before), harnesses(point))) changes.push({ label });
  const served = added(models(before), models(point));
  if (served.length > 0) changes.push({ label: `Model: ${served.join(", ")}` });
  return changes.length > 0 ? changes : [{ label: "Run again" }];
}

/** What changed as one line, for a tooltip or a list's title: "Workflow changed, fact 0.28.0". */
export function changesText(changes: readonly HistoryChange[]): string {
  return changes.map((change) => change.label).join(", ");
}

/**
 * The task's timeline, oldest first: its points with no variant forced. `truncated`: older ones were not read, so the
 * oldest read only says what the next one changed from.
 */
export function timelineOf(points: readonly Point[], truncated: boolean): HistoryEntry[] {
  const timeline = points.filter((point) => !point.experiment);
  const skipped = truncated && timeline.length > 1 ? 1 : 0;
  return timeline.slice(skipped).map((point, index) => {
    const before = timeline[index + skipped - 1];
    const number = index + skipped;
    return {
      point,
      number: number === 0 ? undefined : number,
      changes: changesOf(before, point),
      before,
    };
  });
}

/** The versions some runs ran on, each once: a comparison goes on while they change. */
function versionsOf(
  ran: readonly { config_version?: string | null; fact_version?: string | null }[],
): HistoryChange[] {
  const each = (values: (string | null | undefined)[]) => [
    ...new Set(values.flatMap((value) => value ?? [])),
  ];
  return [
    ...each(ran.map((run) => run.config_version)).map((version) => ({
      label: "Workflow",
      version: shortVersion(version),
    })),
    ...each(ran.map((run) => run.fact_version)).map((version) => ({ label: `fact ${version}` })),
  ];
}

/** A comparison's lines, oldest first: each variant's runs, against the default's of the same comparison. */
export function comparisonOf(points: readonly Point[], experiment: string): HistoryEntry[] {
  const compared = points.filter((point) => point.experiment === experiment);
  return compared.map((point) => ({
    point,
    number: undefined,
    changes: versionsOf(point.run_list ?? []),
    before:
      point.variant === "default"
        ? undefined
        : compared.findLast(
            (other) =>
              other.variant === "default" &&
              other.config_version === point.config_version &&
              other.fact_version === point.fact_version,
          ),
  }));
}

/** A benchmark task's comparisons: each experiment some point forced a variant of, in the order first met. */
export function comparisons(points: readonly Point[]): string[] {
  return [...new Set(points.flatMap((point) => (point.experiment ? [point.experiment] : [])))];
}

/** One run of a benchmark task, and what it ran on. */
export interface BenchmarkRunRow {
  run: Schemas["PointRun"];
  what: string;
}

/** Every run of `points` (oldest first), newest first. */
export function runRows(points: readonly Point[]): BenchmarkRunRow[] {
  let before: Point | undefined;
  const rows = points.flatMap((point) => {
    const variant = point.experiment ? `${point.experiment}: ${point.variant ?? ""}` : undefined;
    const changed = changesText(changesOf(before, point));
    if (!point.experiment) before = point;
    return (point.run_list ?? []).map((run) => {
      const ranOn = versionsOf([run]).map(({ label, version }) =>
        version ? `${label} ${version}` : label,
      );
      return { run, what: variant ? [variant, ...ranOn].join(", ") : changed };
    });
  });
  return rows.sort((a, b) => b.run.created_at.localeCompare(a.run.created_at));
}

/** Why Run is off: there is nothing to run, or it is going already; undefined while it can run. */
export function whyNoRun(progress: Schemas["TaskProgress"] | undefined): string | undefined {
  if (progress?.state === "up_to_date") return "Nothing changed since the last runs.";
  if (progress?.state === "running") return "Running now.";
  if (progress?.state === "waiting") return "Waiting behind the ready tasks.";
  return undefined;
}
