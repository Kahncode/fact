import type { Schemas } from "@/api/client";
import type { Point } from "@/lib/graph-paths";
import type { GraphEdge } from "@/lib/run-graph";

// The share on each edge of the Insights graph (docs/spec/ui-insights.md, Stages): of the runs that moved on from a
// stage, how many first went this way, so a stage's shares add up to 100%.

export type EdgeRuns = Schemas["EdgeRuns"];

/** Fewer runs of the version than this in the window say nothing about how often an edge is taken. */
export const MIN_SHARE_RUNS = 10;

/** Whole percents of `counts` that add up to 100: rounded down, the largest remainders up. */
function percents(counts: readonly number[]): number[] {
  const total = counts.reduce((sum, count) => sum + count, 0);
  const exact = counts.map((count) => (count * 100) / total);
  const whole = exact.map(Math.floor);
  const left = 100 - whole.reduce((sum, value) => sum + value, 0);
  exact
    .map((value, at) => ({ at, rest: value - Math.floor(value) }))
    .sort((a, b) => b.rest - a.rest)
    .slice(0, left)
    .forEach(({ at }) => (whole[at] = (whole[at] ?? 0) + 1));
  return whole;
}

function between(from: Point, to: Point, share: number): Point {
  return { x: from.x + (to.x - from.x) * share, y: from.y + (to.y - from.y) * share };
}

/** The label of each drawn edge (`source->target`) a run took and not every one. */
export function edgeShares(
  edges: readonly Pick<GraphEdge, "source" | "target">[],
  counted: readonly EdgeRuns[],
  runs: number,
): Map<string, string> {
  const shares = new Map<string, string>();
  if (runs < MIN_SHARE_RUNS) return shares;
  const counts = new Map(counted.map((edge) => [`${edge.source}->${edge.target}`, edge.runs]));
  const out = new Map<string, { key: string; runs: number }[]>();
  for (const { source, target } of edges) {
    const key = `${source}->${target}`;
    const taken = counts.get(key);
    if (taken) out.set(source, [...(out.get(source) ?? []), { key, runs: taken }]);
  }
  for (const group of out.values()) {
    if (group.length < 2) continue; // every run that moved on took it
    percents(group.map((edge) => edge.runs)).forEach((percent, at) => {
      // another way out was taken too, however rarely: none reads 100%
      const label = percent === 0 ? "<1%" : percent === 100 ? ">99%" : `${String(percent)}%`;
      shares.set(group[at]?.key ?? "", label);
    });
  }
  return shares;
}

const BESIDE = { across: 7, along: 18 }; // above a horizontal stretch, right of a vertical one
const FROM_START = 40; // how far along a long stretch its label stands: edges sharing a gutter leave apart

/**
 * Where an edge's label stands, beside the longest stretch of its path (`@/lib/graph-paths`): its middle on a curve or a
 * short one, else near the end it starts at.
 */
export function labelPoint(path: string): Point | undefined {
  let pen: Point = { x: 0, y: 0 };
  let longest = 0;
  let found: Point | undefined;
  for (const [, command, rest] of path.matchAll(/([MLCQ])([^MLCQ]*)/g)) {
    const values = (rest?.match(/-?[\d.]+/g) ?? []).map(Number);
    const end = { x: values.at(-2) ?? 0, y: values.at(-1) ?? 0 };
    const length = Math.hypot(end.x - pen.x, end.y - pen.y);
    if ((command === "L" || command === "C") && length > longest) {
      longest = length;
      // a cubic's middle leans on its control points: an arc's is at its top
      const [ax = 0, ay = 0, bx = 0, by = 0] = command === "C" ? values : [];
      const middle =
        command === "C"
          ? { x: (pen.x + 3 * ax + 3 * bx + end.x) / 8, y: (pen.y + 3 * ay + 3 * by + end.y) / 8 }
          : between(pen, end, Math.min(0.5, FROM_START / length));
      found =
        Math.abs(end.x - pen.x) >= Math.abs(end.y - pen.y)
          ? { x: middle.x, y: middle.y - BESIDE.across }
          : { x: middle.x + BESIDE.along, y: middle.y };
    }
    pen = end;
  }
  return found;
}
