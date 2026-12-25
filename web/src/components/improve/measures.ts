import type { Schemas } from "@/api/client";
import {
  DOLLARS,
  DURATION,
  SCORE,
  SHARE,
  type SpreadFormat,
} from "@/components/insights/spread-format";
import { scoreLabel } from "@/lib/improve";

// What a benchmark task's runs are measured by, each treated the same (docs/spec/benchmarks.md, The Benchmarks view):
// the runs that succeeded, their cost, their machine time, and each score a scorer gave them.

type Point = Schemas["PointOut"];
type Spread = Schemas["PointSpread"];

export interface Measure {
  id: string;
  label: string;
  /** Its median, lowest and highest over a version's ended runs; null without any. */
  spread: (point: Point) => Spread | null;
  format: SpreadFormat;
  /** Which way is better; `unknown` for a score, which only its scorer knows. */
  better: "lower" | "higher" | "unknown";
}

export const COST: Measure = {
  id: "cost",
  label: "Cost",
  spread: (point) => point.cost_usd ?? null,
  format: DOLLARS,
  better: "lower",
};

export const TIME: Measure = {
  id: "time",
  label: "Machine time",
  spread: (point) => point.machine_seconds ?? null,
  format: DURATION,
  better: "lower",
};

export const SUCCEEDED: Measure = {
  id: "succeeded",
  label: "Succeeded",
  spread: (point) => {
    if (point.runs === 0) return null;
    const share = point.succeeded / point.runs;
    return { median: share, low: share, high: share, count: point.runs };
  },
  format: SHARE,
  better: "higher",
};

export function scoreMeasure(name: string): Measure {
  return {
    id: `score-${name}`,
    label: scoreLabel(name),
    spread: (point) => point.scores?.[name] ?? null,
    format: SCORE,
    better: "unknown",
  };
}

/** Every score the points have, the newest point's first and in its order: a scorer's own score leads. */
export function scoreMeasures(points: readonly Point[]): Measure[] {
  const names = [...points].reverse().flatMap((point) => point.score_names ?? []);
  return [...new Set(names)].map(scoreMeasure);
}
