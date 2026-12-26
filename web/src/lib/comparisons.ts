import type { Schemas } from "@/api/client";

// What the pages of the comparisons share that shows nothing itself (docs/spec/benchmarks.md, Comparisons).

export type ComparisonRow = Schemas["ComparisonRow"];

export const NEXT_STEPS: Record<Schemas["ComparisonVerdict"]["next_step"], string> = {
  ship: "Ship",
  try_live: "Try on live runs",
  run_more: "Run more",
  drop: "Drop",
};

/** It has not ended: it waits for a turn or its runs go. */
export function isGoing({ state }: Pick<ComparisonRow, "state">): boolean {
  return state === "waiting" || state === "running";
}

/** It was stopped or ended early: no report is written by itself. */
export function isHalted({ state }: Pick<ComparisonRow, "state">): boolean {
  return state === "stopped" || state === "ended_early";
}

/** `1 task`, `3 tasks`. */
export function counted(count: number, noun: string): string {
  return `${String(count)} ${noun}${count === 1 ? "" : "s"}`;
}

/** What New comparison's address says: `?experiment=` chooses one, `?from=` fills the form in as a comparison was. */
export interface NewComparisonSearch {
  experiment?: string | undefined;
  from?: number | undefined;
}

export function parseNewComparison(search: Record<string, unknown>): NewComparisonSearch {
  const from = Number(search.from);
  return {
    ...(typeof search.experiment === "string" && { experiment: search.experiment }),
    ...(Number.isInteger(from) && from > 0 && { from }),
  };
}
