import type { Schemas } from "@/api/client";

type Run = Schemas["RunDetail"];
type Live = Schemas["WorkflowStatus"];

/** Why the run waits: the open gate, what the workflow says (such as the usage limit until a time), or the review. */
export function waitReason(run: Run, live: Live | undefined): string | null {
  if (run.status === "finished") return null;
  if (live?.gate) {
    const summary = live.gate.details?.summary;
    return `Waiting for you: ${typeof summary === "string" && summary ? summary : live.gate.kind}`;
  }
  if (live?.waiting) return `Waiting: ${live.waiting}`;
  if (run.status !== "waiting") return null;
  const latest = run.steps.findLast((step) => step.status !== "finished");
  if (latest?.stage_id === "wait_for_review") return "Waiting for a review of its PRs";
  if (latest?.kind === "gate") return "Waiting for you at a gate";
  return "Waiting";
}
