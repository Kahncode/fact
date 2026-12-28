import type { Schemas } from "@/api/client";
import { apiDate } from "@/lib/format";

// A run's usage per step attempt and its totals: this mirrors
// `fact.core.step_usage` line for line, and both are tested against the same case (`src/test/usage-case.json`), so the
// run page and Insights never disagree. A cost neither reported by the harness or the script nor estimated (Codex's) is null (unknown),
// never 0, left out of the totals, which count the steps that ran a model without one.

type Step = Schemas["StepOut"];

/** The route of a step that ran no model. */
export const NONE = "—";

/** One step attempt's usage, or (from `total`) several summed, `attempt` then being their count. */
export interface Usage {
  stage: string;
  name: string | null;
  attempt: number;
  /** `harness / model` (`route`), or `—` for a step that ran no model. */
  route: string;
  /** Wall time in seconds; null while the step has not ended. */
  durationS: number | null;
  /** Every prompt token; the cache counts are part of it. */
  tokensIn: number;
  tokensOut: number;
  cacheRead: number;
  cacheWrite: number;
  /** USD; null when unknown. */
  cost: number | null;
  /** The session was cut short: the tokens of the messages received. */
  partial: boolean;
  turns: number | null;
  /** The input of the session's largest turn; for a total, the largest step's. */
  peakContext: number | null;
  /** For totals: the steps that ran a model and whose cost is null. */
  unknownCosts: number;
}

/** `harness / provider · model`, without the parts that are unknown. */
export function route(
  harness: string | null,
  model: string | null,
  provider: string | null = null,
): string {
  const served = [provider, model].filter(Boolean).join(" · ");
  if (!harness && !served) return NONE;
  return [harness, served].filter(Boolean).join(" / ");
}

function seconds(start: string | null, end: string | null): number | null {
  if (!start || !end) return null;
  return Math.max((apiDate(end).getTime() - apiDate(start).getTime()) / 1000, 0);
}

/** The model a step shows: the main one that answered, else (its harness reported none) the one its code asked for. */
export function shownModel(step: Pick<Step, "model" | "served_model">): string | null {
  return step.served_model ?? step.model;
}

/** The model a step's code asked for, where another one was served; else null. */
export function askedModel(step: Pick<Step, "model" | "served_model">): string | null {
  return step.model !== shownModel(step) ? step.model : null;
}

/** The models that answered a step beside the one it shows. */
export function otherModels(
  step: Pick<Step, "model" | "served_model" | "served_models">,
): string[] {
  const main = shownModel(step);
  return (step.served_models ?? []).map(({ model }) => model).filter((model) => model !== main);
}

/** `and 2 other models`; null for none. */
export function othersText(models: readonly string[]): string | null {
  if (models.length === 0) return null;
  return `and ${String(models.length)} other ${models.length === 1 ? "model" : "models"}`;
}

/** A step as the runs API returns it. */
export function fromStep(
  step: Pick<
    Step,
    | "stage_id"
    | "name"
    | "attempt"
    | "harness"
    | "model"
    | "provider"
    | "served_model"
    | "started_at"
    | "ended_at"
    | "tokens_in"
    | "tokens_out"
    | "cache_read_tokens"
    | "cache_write_tokens"
    | "cost_usd"
    | "usage_partial"
    | "turns"
    | "peak_context_tokens"
  >,
): Usage {
  return {
    stage: step.stage_id,
    name: step.name,
    attempt: step.attempt,
    route: route(step.harness, shownModel(step), step.provider),
    durationS: seconds(step.started_at, step.ended_at),
    tokensIn: step.tokens_in,
    tokensOut: step.tokens_out,
    cacheRead: step.cache_read_tokens,
    cacheWrite: step.cache_write_tokens,
    cost: step.cost_usd === null ? null : Number(step.cost_usd),
    partial: step.usage_partial,
    turns: step.turns,
    peakContext: step.peak_context_tokens,
    unknownCosts: 0,
  };
}

/** `stage:name`, the label of a step. */
export function label(usage: Usage): string {
  return usage.name ? `${usage.stage}:${usage.name}` : usage.stage;
}

/** Uncached input: the prompt tokens neither read from nor written to the cache. */
export function freshIn(usage: Usage): number {
  return Math.max(usage.tokensIn - usage.cacheRead - usage.cacheWrite, 0);
}

/** A step that ran a model, or any that reported tokens or a cost: the rows of the usage tables. */
export function hasUsage(usage: Usage): boolean {
  return usage.route !== NONE || usage.tokensIn > 0 || usage.tokensOut > 0 || usage.cost !== null;
}

export function costUnknown(usage: Usage): boolean {
  return usage.cost === null && usage.route !== NONE;
}

/** The steps summed: `attempt` is their count, peak context the largest step's (never a sum), cost the known ones. */
export function total(steps: readonly Usage[], stage = "Total"): Usage {
  const sum = (of: (usage: Usage) => number) => steps.reduce((acc, usage) => acc + of(usage), 0);
  return {
    stage,
    name: null,
    attempt: steps.length,
    route: "",
    durationS: sum((usage) => usage.durationS ?? 0),
    tokensIn: sum((usage) => usage.tokensIn),
    tokensOut: sum((usage) => usage.tokensOut),
    cacheRead: sum((usage) => usage.cacheRead),
    cacheWrite: sum((usage) => usage.cacheWrite),
    cost: sum((usage) => usage.cost ?? 0),
    partial: steps.some((usage) => usage.partial),
    turns: sum((usage) => usage.turns ?? 0),
    peakContext: Math.max(0, ...steps.map((usage) => usage.peakContext ?? 0)),
    unknownCosts: steps.filter(costUnknown).length,
  };
}

/** The steps that ran a model grouped by `harness / model`, in the order each route first ran. */
export function byRoute<T extends Usage>(steps: readonly T[]): Map<string, T[]> {
  const groups = new Map<string, T[]>();
  for (const usage of steps) {
    if (usage.route === NONE) continue;
    groups.set(usage.route, [...(groups.get(usage.route) ?? []), usage]);
  }
  return groups;
}

/**
 * What each column of the usage tables means, shown once, on the column's header.
 */
export const USAGE_HINTS = {
  duration: "Wall time, including time spent waiting for a human.",
  turns: "The model calls of the whole session, including the parts Claude Code woke again.",
  peakContext:
    "The largest single turn's input (uncached input, cache read and cache write). A total shows the largest step's, not a sum.",
  uncachedInput:
    "Prompt tokens neither read from nor written to the cache: only a few per turn, because Claude Code caches each prompt up to its end, so new input is billed as cache write.",
  cacheRead:
    "The cached prompt, counted again on every turn that reads it. Summed over every turn.",
  cacheWrite:
    "New input written to the cache, billed at the cache write rate. Summed over every turn.",
  output: "The tokens the model wrote. Summed over every turn.",
  cost: "At API prices, even on a subscription: what the harness or the script reported or, for Codex, which reports tokens only, their price at OpenAI's published rates. A cost fact cannot know is unknown, never $0: a total adds the known costs and counts the unknown ones.",
} as const;
