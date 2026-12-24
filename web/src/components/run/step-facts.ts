import type { Schemas } from "@/api/client";
import { elapsedSeconds, formatDuration, formatUsd } from "@/lib/format";

// A step attempt's time and cost as its details, its panel and its page on a narrow window write them.

type Step = Schemas["StepOut"];

/** How long the attempt took, or has run so far. */
export function stepDuration(step: Step, now: Date): string {
  const seconds = elapsedSeconds(step.started_at, step.ended_at, now);
  return seconds === null ? "—" : formatDuration(seconds);
}

export function stepCost(step: Step): string {
  if (step.cost_usd !== null)
    return formatUsd(step.cost_usd) + (step.usage_partial ? " (cut short)" : "");
  return step.harness ? "unknown" : "—";
}

/** A gate has no output, and a step not started yet has none so far. */
export function hasOutput(step: Step): boolean {
  return step.executor !== "gate" && step.started_at !== null;
}
