import type { Schemas } from "@/api/client";
import { apiDate, formatDateTime } from "@/lib/format";

type Run = Schemas["RunDetail"];
type Live = Schemas["WorkflowStatus"];

type Hold = Schemas["RunHold"];

/** What holds a run waiting for a slot: its pool's pause, and until when (a person's pause has no end). */
export function holdText(hold: Hold): string {
  const until = hold.paused_until
    ? `until ${formatDateTime(apiDate(hold.paused_until))}`
    : "until a person resumes its pool";
  return `Held ${until}: pool ${hold.pool} is paused`;
}

/**
 * Why the run waits: its pool's pause, the open gate, what the workflow says (such as waiting for a free slot), or
 * the review.
 */
export function waitReason(run: Run, live: Live | undefined): string | null {
  if (run.status === "finished") return null;
  if (run.pool_hold) return holdText(run.pool_hold);
  if (live?.gate) {
    const summary = live.gate.details?.summary;
    return `Waiting for you: ${typeof summary === "string" && summary ? summary : live.gate.stage}`;
  }
  if (live?.waiting) return `Waiting: ${live.waiting}`;
  if (run.status !== "waiting") return null;
  const latest = run.steps.findLast((step) => step.status !== "finished");
  if (latest?.stage_id === "wait_for_review") return "Waiting for a review of its PRs";
  if (latest?.executor === "gate") return "Waiting for you at a gate";
  return "Waiting";
}
