import type { Schemas } from "@/api/client";
import { fixMessage, type Fix } from "@/components/needs-you/fix-message";
import { dropMessage, shipMessage } from "@/lib/improve";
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
/** Plan on a red default branch. */
export const PLAN_RED_BRANCH = "Plan a fix for these failed checks.";
/** Fix with AI. */
export const FIX_ERROR = "Fix this error.";
/** AI edit. */
export const AI_EDIT = "What is out of date in `.fact/`?";
/** New experiment. */
export const NEW_EXPERIMENT = "Help me set up an experiment.";
/** New scorer. */
export const NEW_SCORER = "Help me write a scorer.";
/** Ship, on an experiment. */
export const SHIP_VARIANT = "Ship this variant.";
/** Drop, on an experiment. */
export const DROP_EXPERIMENT = "Drop this experiment.";

/** What Plan or Chat on `task` sends; none on a task neither held nor to plan (ready, done), whose chat waits. */
export function taskMessage(task: Schemas["TaskDetail"]): string | undefined {
  if (task.state === "needs_human") return WHY_HELD;
  return isToPlan(task) ? PLAN_TASK : undefined;
}

/** Plan on a red default branch, with its failed `checks`. */
export function redBranchMessage(checks: string): string {
  return `${PLAN_RED_BRANCH}\n\n${untrustedBlock("the failed checks", checks)}`;
}

/** Fix with AI, with the error and what fixed means. */
export function fixErrorMessage(fix: Fix & { home: string; factVersion: string }): string {
  const error = untrustedBlock("fact's check of the project", fix.error);
  return `${FIX_ERROR}\n\n${fixMessage({ ...fix, error })}`;
}

/** An analysis report, and which. */
export interface Report {
  source: string;
  text: string;
}

const withReport = (message: string, report: Report | undefined) =>
  report ? `${message}\n\n${untrustedBlock(report.source, report.text)}` : message;

/** Ship, as `fact.api.experiment_edits` starts it: here only for the field of an AI edit already going. */
export function shipVariantMessage(name: string, variant: string, report: Report | undefined) {
  return withReport(`${SHIP_VARIANT}\n\n${shipMessage(name, variant)}`, report);
}

/** Drop, as `fact.api.experiment_edits` starts it: here only for the field of an AI edit already going. */
export function dropExperimentMessage(name: string, report: Report | undefined) {
  return withReport(`${DROP_EXPERIMENT}\n\n${dropMessage(name)}`, report);
}
