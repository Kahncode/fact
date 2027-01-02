import type { Schemas } from "@/api/client";
import { poolName } from "@/lib/runners";

// What the pages of the comparisons share that shows nothing itself (docs/spec/benchmarks.md, Comparisons).

export type ComparisonRow = Schemas["ComparisonRow"];

export const NEXT_STEPS: Record<NonNullable<Schemas["ComparisonVerdict"]["next_step"]>, string> = {
  ship: "Ship",
  try_live: "Try on live runs",
  run_more: "Run more",
  drop: "Drop",
};

/** What a comparison is called: its experiment, or `Runner pools` when it compares pools alone. */
export function comparisonName(experiment: string | null): string {
  return experiment ?? "Runner pools";
}

/** Its setups' names, the reference first. */
export function setupNames({
  setups,
  reference,
}: Pick<ComparisonRow, "setups" | "reference">): string[] {
  return [reference, ...setups.map(({ name }) => name).filter((name) => name !== reference)];
}

/** The short name of the pool all its setups share; undefined when they are on several. */
export function sharedPool({ setups }: Pick<ComparisonRow, "setups">): string | undefined {
  const [first, ...others] = new Set(setups.map(({ pool }) => pool));
  return first !== undefined && others.length === 0 ? poolName(first) : undefined;
}

/** It has not ended: it waits for a turn or its runs go. */
export function isGoing({ state }: Pick<ComparisonRow, "state">): boolean {
  return state === "waiting" || state === "running";
}

/** It was stopped or ended early: no report is written by itself. */
export function isHalted({ state }: Pick<ComparisonRow, "state">): boolean {
  return state === "stopped" || state === "ended_early";
}

/** Why an undeclared comparison is one, when which of the three is gone is not known. */
export const UNDECLARED =
  "The project no longer declares the experiment, one of the variants or one of the runner pools.";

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
