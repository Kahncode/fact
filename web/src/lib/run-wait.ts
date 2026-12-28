import type { Schemas } from "@/api/client";
import { apiDate, formatDateTime } from "@/lib/format";

type Run = Schemas["RunDetail"];
type Live = Schemas["WorkflowStatus"];

type Hold = Schemas["RunHold"];

/** A CI job an approved PR's merge waits on a person's deployment approval for (`fact.sdk.deployment_waits`). */
type HeldDeployment = Schemas["HeldDeployment"];

/** The jobs the run's open review wait holds an approval for: none unless it waits for a deployment approval. */
export function awaitedDeployments(run: Pick<Run, "steps">): HeldDeployment[] {
  const open = run.steps.findLast((step) => step.status !== "finished");
  if (open?.stage_id !== "wait_for_review") return [];
  const details = open.outputs?.details as Partial<Schemas["GateDetails"]> | undefined;
  return details?.awaiting_approval ?? [];
}

function deploymentText(jobs: readonly HeldDeployment[]): string {
  const places = jobs.map((job) => `${job.environment} on ${job.url}`);
  return `Waiting for a deployment approval: ${[...new Set(places)].join(", ")}`;
}

/**
 * What holds a run waiting for a slot: its pool's pause (a person's has no end) or its project's daily budget, and
 * until when; or the one pool it keeps to, which has no runner.
 */
export function holdText(hold: Hold): string {
  if (hold.held_by === "daily_budget") {
    const until = hold.paused_until ? ` until ${formatDateTime(apiDate(hold.paused_until))}` : "";
    return `Held${until}: the project spent its daily budget`;
  }
  if (hold.held_by === "no_runner") return `Held: ${hold.detail}`;
  const until = hold.paused_until
    ? `until ${formatDateTime(apiDate(hold.paused_until))}`
    : "until a person resumes its pool";
  return `Held ${until}: pool ${hold.pool} is paused`;
}

/**
 * Why the run waits: its pool's pause, the open gate, what the workflow says (such as waiting for a free slot), a
 * deployment approval, or the review.
 */
export function waitReason(run: Run, live: Live | undefined): string | null {
  if (run.status === "finished") return null;
  if (run.pool_hold) return holdText(run.pool_hold);
  if (live?.gate) {
    const summary = live.gate.details?.summary ?? "";
    return `Waiting for you: ${summary === "" ? live.gate.stage : summary}`;
  }
  if (live?.waiting) return `Waiting: ${live.waiting}`;
  if (run.status !== "waiting") return null;
  const deployments = awaitedDeployments(run);
  if (deployments.length > 0) return deploymentText(deployments);
  const latest = run.steps.findLast((step) => step.status !== "finished");
  if (latest?.stage_id === "wait_for_review") return "Waiting for a review of its PRs";
  if (latest?.executor === "gate") return "Waiting for you at a gate";
  return "Waiting";
}
