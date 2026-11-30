import type { Schemas } from "@/api/client";

// How runs and steps read and which colour they take (the status tokens of `src/styles/index.css`).

export const OUTCOME_LABELS: Record<string, string> = {
  succeeded: "Succeeded",
  nothing_to_do: "Nothing to do",
  failed: "Failed",
  needs_human: "Needs a person",
  stopped: "Stopped",
};

const STEP_OUTCOME_LABELS: Record<string, string> = {
  passed: "Passed",
  failed_checks: "Checks failed",
  failed_error: "Failed",
  needs_human: "Needs a person",
  over_budget: "Over budget",
  stopped_by_monitor: "Stopped by a monitor",
  stopped: "Stopped",
  rate_limited: "Usage limit",
};

interface Stated {
  status: string;
  outcome: string | null;
}

const ACTIVE_LABELS: Record<string, string> = {
  queued: "Queued",
  running: "Running",
  waiting: "Waiting",
};

/** One word for where a run stands: queued, running or waiting while it goes, else how it ended. */
export function runState({ status, outcome }: Stated): string {
  if (status !== "finished") return ACTIVE_LABELS[status] ?? status;
  return outcome ? (OUTCOME_LABELS[outcome] ?? outcome) : "Ended";
}

/** The background class of a run's status dot. */
export function runTone({ status, outcome }: Stated): string {
  if (status === "queued") return "bg-status-queued";
  if (status === "running") return "bg-status-running";
  if (status === "waiting" || outcome === "needs_human") return "bg-status-waiting";
  if (outcome === "failed") return "bg-status-failed";
  if (outcome === "stopped") return "bg-status-queued";
  return "bg-status-passed";
}

/** The background class of a step's bar or dot. */
export function stepTone({ status, outcome }: Stated): string {
  if (status === "queued") return "bg-status-queued";
  if (status === "running") return "bg-status-running";
  if (status === "waiting" || outcome === "needs_human" || outcome === "rate_limited") {
    return "bg-status-waiting";
  }
  if (outcome === "passed") return "bg-status-passed";
  if (outcome === "stopped") return "bg-status-queued";
  return "bg-status-failed";
}

/** "Passed", "Checks failed", or the status while it is not finished. */
export function stepState({ status, outcome }: Stated): string {
  if (status !== "finished" || !outcome) return ACTIVE_LABELS[status] ?? status;
  return STEP_OUTCOME_LABELS[outcome] ?? outcome;
}

/** Where an active run is (its current stage), or how a finished one ended. */
export function stageOrOutcome(
  run: Pick<Schemas["RunRow"], "status" | "outcome" | "current_stage">,
): string {
  if (run.status === "finished") {
    return run.outcome ? (OUTCOME_LABELS[run.outcome] ?? run.outcome) : "Ended";
  }
  return run.current_stage?.label ?? "Not started";
}
