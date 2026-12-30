import type { Schemas } from "@/api/client";
import type { Status } from "@/lib/status";

// How runs and steps read and which status (colour) they take.

export const OUTCOME_LABELS: Record<Schemas["RunOutcome"], string> = {
  succeeded: "Succeeded",
  nothing_to_do: "Nothing to do",
  failed: "Failed",
  needs_human: "Needs you",
  stopped: "Stopped",
};

const STEP_OUTCOME_LABELS: Record<Schemas["StepOutcome"], string> = {
  passed: "Passed",
  failed_checks: "Checks failed",
  failed_error: "Failed",
  needs_human: "Needs you",
  stopped_by_monitor: "Stopped by a monitor",
  stopped: "Stopped",
};

/** Where a run stands: every answer that shows one has both, and what paused it when it can be paused. */
export type RunStanding = Pick<Schemas["RunOut"], "status" | "outcome" | "paused">;
type StepStanding = Pick<Schemas["StepOut"], "status" | "outcome">;

const ACTIVE_LABELS: Record<Exclude<Schemas["RunStatus"], "finished">, string> = {
  queued: "Queued",
  running: "Running",
  waiting: "Waiting",
};

/** One word for where a run stands: queued, running, waiting or paused while it goes, else how it ended. */
export function runState({ status, outcome, paused }: RunStanding): string {
  if (paused) return "Paused";
  if (status !== "finished") return ACTIVE_LABELS[status];
  return outcome ? OUTCOME_LABELS[outcome] : "Ended";
}

/** The status a run's dot shows. */
export function runStatus({ status, outcome, paused }: RunStanding): Status {
  if (paused) return "paused";
  if (status === "queued") return "queued";
  if (status === "running") return "running";
  if (status === "waiting" || outcome === "needs_human") return "waiting";
  if (outcome === "failed") return "failed";
  if (outcome === "stopped") return "queued";
  return "passed";
}

/** Whether the step is going on a machine that is gone, which pauses its run: every other pause is between steps. */
export function isPausedStep(
  { status }: Pick<StepStanding, "status">,
  run: Pick<Schemas["RunOut"], "paused">,
): boolean {
  return status !== "finished" && run.paused?.cause === "runner_disconnected";
}

/** The status a step's bar or dot shows. */
export function stepStatus(step: StepStanding, run: Pick<Schemas["RunOut"], "paused">): Status {
  const { status, outcome } = step;
  if (isPausedStep(step, run)) return "paused";
  if (status === "queued") return "queued";
  if (status === "running") return "running";
  if (status === "waiting" || outcome === "needs_human") return "waiting";
  if (outcome === "passed") return "passed";
  if (outcome === "stopped") return "queued";
  return "failed";
}

/** "Passed", "Checks failed", or the status while it is not finished. */
export function stepState(step: StepStanding, run: Pick<Schemas["RunOut"], "paused">): string {
  const { status, outcome } = step;
  if (isPausedStep(step, run)) return "Paused";
  if (status !== "finished") return ACTIVE_LABELS[status];
  return outcome ? STEP_OUTCOME_LABELS[outcome] : status;
}

/** Where an active run is (its current stage, or that it is paused), or how a finished one ended. */
export function stageOrOutcome(
  run: Pick<Schemas["RunRow"], "status" | "outcome" | "current_stage" | "paused">,
): string {
  if (run.paused) return "Paused";
  if (run.status === "finished") {
    return run.outcome ? OUTCOME_LABELS[run.outcome] : "Ended";
  }
  return run.current_stage?.label ?? "Not started";
}
