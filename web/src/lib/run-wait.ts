import type { Schemas } from "@/api/client";
import { apiDate, formatDateTime } from "@/lib/format";
import { poolName } from "@/lib/runners";

type Run = Schemas["RunDetail"];
type Live = Schemas["WorkflowStatus"];

type Pause = Schemas["RunPause"];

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

const PAUSE_WORDS: Record<Schemas["PauseCause"], (pause: Pause) => string> = {
  usage_reserve: (pause) => `${untilOf(pause)}: pool ${poolOf(pause)} reached its usage reserve`,
  person: (pause) => `Until a person resumes pool ${poolOf(pause)}`,
  misconfigured: (pause) => `Until pool ${poolOf(pause)} is fixed and resumed`,
  daily_budget: (pause) => `${untilOf(pause)}: the daily budget is spent`,
  no_runner: () => "No runner is connected",
  runner_disconnected: (pause) => `Runner ${pause.machine_id ?? ""} is disconnected`,
};

function untilOf({ until }: Pause): string {
  return until ? `Until ${formatDateTime(apiDate(until))}` : "Until it is resumed";
}

function poolOf({ pool }: Pause): string {
  return poolName(pool ?? "");
}

/** What paused a run and until when (docs/spec/ui-runs.md, Runs): the one text of a pause, everywhere it shows. */
export function pauseText(pause: Pause): string {
  return PAUSE_WORDS[pause.cause](pause);
}

/** The same where a task's row says what its run does, in lower case. */
export function pauseWords(pause: Pause): string {
  const text = pauseText(pause);
  return text.charAt(0).toLowerCase() + text.slice(1);
}

/**
 * Why the run waits: what paused it, the open gate, what the workflow says (such as waiting for a free slot), a
 * deployment approval, or the review.
 */
export function waitReason(run: Run, live: Live | undefined): string | null {
  if (run.status === "finished") return null;
  if (run.paused) return pauseText(run.paused);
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
