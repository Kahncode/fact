import type { Schemas } from "@/api/client";
import { fixMessage, type Fix } from "@/components/needs-you/fix-message";
import { isToPlan } from "@/lib/planning-draft";
import { untrustedBlock } from "@/lib/untrusted";

// The default message each button that starts a chat sends with the click, as the person's own
// (docs/spec/planning-sessions.md, Starting), word for word as that table. A chat not started holds it in its field. What
// a program or an agent wrote that goes with one (failed checks, an error, a report) goes in whole, as data. A New chat
// has none. The prompts for the person's own agent are not these (`chat-prompts.ts`).

/** Chat on a gate. */
export const HELP_ANSWER = "Help me answer this.";
/** Chat on a held task. */
export const WHY_HELD = "Why is this held, and what should I do?";
/** Plan on a task or an idea. */
export const PLAN_TASK = "Plan this task.";
/** Fix with AI on a red default branch. */
export const FIX_RED_BRANCH = "Plan a fix for these failed checks.";
/** Fix with AI on a refused `.fact/` or a workflow's error. */
export const FIX_ERROR = "Fix this error.";
/** AI edit. */
export const AI_EDIT = "What is out of date in `.fact/`?";
/** New experiment. */
export const NEW_EXPERIMENT = "Help me set up an experiment.";
/** New scorer. */
export const NEW_SCORER = "Help me write a scorer.";
/** Chat on a comparison, an experiment or a benchmark task. */
export const HELP_DECIDE = "Help me decide what to do with these results.";
/** Run more, on a comparison. */
export const RUN_MORE = "Run more.";
/** Drop, on an experiment or a comparison. */
export const DROP_EXPERIMENT = "Drop this experiment.";

/** Ship, on an experiment or a comparison, naming the variant when one is meant. */
export function shipVariant(variant?: string | null): string {
  return variant ? `Ship this variant: ${variant}.` : "Ship this variant.";
}

/** Try on live runs, on a comparison. */
export function tryVariant(variant?: string | null): string {
  return variant ? `Try this variant on live runs: ${variant}.` : "Try this variant on live runs.";
}

/** What Plan or Chat on `task` sends; none on a task neither held nor to plan (ready, done), whose chat waits. */
export function taskMessage(task: Schemas["TaskDetail"]): string | undefined {
  if (task.state === "needs_human") return WHY_HELD;
  return isToPlan(task) ? PLAN_TASK : undefined;
}

/** Fix with AI on a red default branch, with its failed `checks`. */
export function redBranchMessage(checks: string): string {
  return `${FIX_RED_BRANCH}\n\n${untrustedBlock("the failed checks", checks)}`;
}

/** Fix with AI, with the error and what fixed means. */
export function fixErrorMessage(fix: Fix & { home: string; factVersion: string }): string {
  const error = untrustedBlock("fact's check of the project", fix.error);
  return `${FIX_ERROR}\n\n${fixMessage({ ...fix, error })}`;
}
