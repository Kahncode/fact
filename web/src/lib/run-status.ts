import type { Schemas } from "@/api/client";
import type { Status } from "@/lib/status";

// How runs and steps read and which status (colour) they take.

export const OUTCOME_LABELS: Record<string, string> = {
  succeeded: "Succeeded",
  nothing_to_do: "Nothing to do",
  failed: "Failed",
  needs_human: "Needs you",
  stopped: "Stopped",
};

const STEP_OUTCOME_LABELS: Record<string, string> = {
  passed: "Passed",
  failed_checks: "Checks failed",
  failed_error: "Failed",
  needs_human: "Needs you",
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

/** The status a run's dot shows. */
export function runStatus({ status, outcome }: Stated): Status {
  if (status === "queued") return "queued";
  if (status === "running") return "running";
  if (status === "waiting" || outcome === "needs_human") return "waiting";
  if (outcome === "failed") return "failed";
  if (outcome === "stopped") return "queued";
  return "passed";
}

/** The status a step's bar or dot shows. */
export function stepStatus({ status, outcome }: Stated): Status {
  if (status === "queued") return "queued";
  if (status === "running") return "running";
  if (status === "waiting" || outcome === "needs_human" || outcome === "rate_limited") {
    return "waiting";
  }
  if (outcome === "passed") return "passed";
  if (outcome === "stopped") return "queued";
  return "failed";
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
