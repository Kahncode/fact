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

/** How a finished step reads, in the graph and wherever the step shows. */
export type StepReading = "passed" | "failed" | "waiting" | "not_approved" | "stopped";

const FINISHED_STEPS: Record<Schemas["StepOutcome"], { reading: StepReading; label: string }> = {
  passed: { reading: "passed", label: "Passed" },
  failed_checks: { reading: "failed", label: "Checks failed" },
  failed_error: { reading: "failed", label: "Failed" },
  needs_human: { reading: "waiting", label: "Needs you" },
  stopped_by_monitor: { reading: "failed", label: "Stopped by a monitor" },
  stopped: { reading: "stopped", label: "Stopped" },
};

const READING_STATUSES: Record<StepReading, Status> = {
  passed: "passed",
  failed: "failed",
  waiting: "waiting",
  not_approved: "queued",
  stopped: "queued",
};

/** Where a run stands: every answer that shows one has both, and what paused it when it can be paused. */
export type RunStanding = Pick<Schemas["RunOut"], "status" | "outcome" | "paused">;
type StepStanding = Pick<
  Schemas["StepOut"],
  "status" | "outcome" | "executor" | "stage_id" | "attempt"
>;
/** What reading a step needs of its run. */
export type StepRun = Pick<Schemas["RunDetail"], "outcome" | "end" | "paused">;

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

/**
 * How a finished step reads. A gate that ended `needs_human` (a question a person declined, a review asking for
 * changes) is Not approved, unless the run ended at that very attempt because it needs a person.
 */
export function finishedStep(
  step: StepStanding & { outcome: Schemas["StepOutcome"] },
  run: Pick<StepRun, "outcome" | "end">,
): { reading: StepReading; label: string } {
  const { executor, outcome, stage_id, attempt } = step;
  const endedHere =
    run.outcome === "needs_human" && run.end?.stage === stage_id && run.end.attempt === attempt;
  if (executor === "gate" && outcome === "needs_human" && !endedHere) {
    return { reading: "not_approved", label: "Not approved" };
  }
  return FINISHED_STEPS[outcome];
}

/** The status a step's bar or dot shows. */
export function stepStatus(step: StepStanding, run: StepRun): Status {
  const { status, outcome } = step;
  if (isPausedStep(step, run)) return "paused";
  if (status === "queued") return "queued";
  if (status === "running") return "running";
  if (status === "waiting") return "waiting";
  return outcome ? READING_STATUSES[finishedStep({ ...step, outcome }, run).reading] : "failed";
}

/** "Passed", "Checks failed", or the status while it is not finished. */
export function stepState(step: StepStanding, run: StepRun): string {
  const { status, outcome } = step;
  if (isPausedStep(step, run)) return "Paused";
  if (status !== "finished") return ACTIVE_LABELS[status];
  return outcome ? finishedStep({ ...step, outcome }, run).label : status;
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
