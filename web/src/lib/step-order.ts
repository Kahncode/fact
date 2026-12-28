import type { Schemas } from "@/api/client";
import { apiDate } from "@/lib/format";

// A run's step attempts as the steps table and the narrow window's list name and order them.

type Step = Schemas["StepOut"];
type Run = Schemas["RunDetail"];

/** When an attempt started, else when it was queued. */
export function startedAt(step: Step): number | null {
  const at = step.started_at ?? step.queued_at;
  return at ? apiDate(at).getTime() : null;
}

/** The attempts in the order they ran, those not started last. */
export function inOrder(steps: readonly Step[]): Step[] {
  return [...steps].sort((a, b) => (startedAt(a) ?? Infinity) - (startedAt(b) ?? Infinity));
}

export function stageLabels(run: Pick<Run, "manifest">): ReadonlyMap<string, string> {
  return new Map((run.manifest ?? []).map((stage) => [stage.id, stage.label]));
}

export function stepLabel(step: Step, labels: ReadonlyMap<string, string>): string {
  return labels.get(step.stage_id) ?? step.name ?? step.stage_id;
}

/** What a step does, when the workflow that ran says. */
export function stepDescription(run: Pick<Run, "manifest">, step: Step): string | undefined {
  return run.manifest?.find((stage) => stage.id === step.stage_id)?.description ?? undefined;
}

/** The attempts of a step's stage, first to last. */
export function attemptsOf(run: Pick<Run, "steps">, step: Step): Step[] {
  return run.steps
    .filter((other) => other.stage_id === step.stage_id)
    .sort((a, b) => a.attempt - b.attempt);
}

/** How much failed, where the step recorded it: "1 of 3 failed", the CI checks of a Wait for CI (`outputs`). */
export function failedPart(step: Step): string | undefined {
  const { failures, checks } = step.outputs ?? {};
  if (!Array.isArray(failures) || failures.length === 0 || typeof checks !== "number")
    return undefined;
  return `${String(failures.length)} of ${String(checks)} failed`;
}
