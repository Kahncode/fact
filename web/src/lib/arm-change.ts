import type { Schemas } from "@/api/client";
import { DEFAULT_ARM } from "@/lib/improve";

// What tells a variant from the default arm (docs/spec/experiments.md, Experiments): with too few runs a median says
// nothing, and while the two 90% intervals overlap the difference may be chance, so neither is shown as a change.

type Arm = Schemas["ArmSummary"];
type Estimate = Schemas["Estimate"];

/** Fewer exposed runs than this in an arm, and its medians say nothing yet. */
export const TOO_FEW = 5;

/** How a measure stands against the default arm's. */
export type ArmChange =
  | { reading: "none" } // one of them has no value
  | { reading: "too_few" }
  | { reading: "unclear" }
  | { reading: "changed"; before: number; after: number };

export function armChange(base: Estimate | undefined, other: Estimate | undefined): ArmChange {
  if (!base || !other) return { reading: "none" };
  if (base.n < TOO_FEW || other.n < TOO_FEW) return { reading: "too_few" };
  if (base.low <= other.high && other.low <= base.high) return { reading: "unclear" };
  return { reading: "changed", before: base.median, after: other.median };
}

const Z90 = 1.645; // a two-sided 90% interval's normal quantile

/** The share of the arm's runs that succeeded, with its 90% interval (Wilson's); none without a run. */
export function successEstimate(arm: Arm): Estimate | undefined {
  const n = arm.runs;
  if (n === 0) return undefined;
  const share = (arm.outcomes?.succeeded ?? 0) / n;
  const scale = 1 + Z90 ** 2 / n;
  const center = (share + Z90 ** 2 / (2 * n)) / scale;
  const half = (Z90 * Math.sqrt((share * (1 - share)) / n + Z90 ** 2 / (4 * n ** 2))) / scale;
  return { n, median: share, low: Math.max(0, center - half), high: Math.min(1, center + half) };
}

/** The default arm, and each variant's, in the order the API gives them. */
export function splitArms(arms: readonly Arm[]): { base: Arm | undefined; variants: Arm[] } {
  return {
    base: arms.find((arm) => arm.variant === DEFAULT_ARM),
    variants: arms.filter((arm) => arm.variant !== DEFAULT_ARM),
  };
}
