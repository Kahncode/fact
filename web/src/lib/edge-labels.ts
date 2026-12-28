import type { Schemas } from "@/api/client";

// The share of each way out of a stage on the Insights graph (docs/spec/ui-insights.md, Stages): of the runs that moved on from a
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

/** The share of each edge (`source->target`) a run took and not every one. */
export function edgeShares(counted: readonly EdgeRuns[], runs: number): Map<string, string> {
  const shares = new Map<string, string>();
  if (runs < MIN_SHARE_RUNS) return shares;
  const out = new Map<string, { key: string; runs: number }[]>();
  for (const { source, target, runs: taken } of counted)
    if (taken > 0)
      out.set(source, [...(out.get(source) ?? []), { key: `${source}->${target}`, runs: taken }]);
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
