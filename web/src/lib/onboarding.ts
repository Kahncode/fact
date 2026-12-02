import type { Schemas } from "@/api/client";
import { nodeStatus, stageRows, type NodeStatus } from "@/lib/run-graph";

// The onboarding run as a wizard (docs/spec/11-ui-and-notifications.md, Projects and New project): its stages in order,
// each done, current or to come, from the run's manifest and steps.

type Run = Pick<Schemas["RunDetail"], "manifest" | "steps" | "status">;
type Step = Schemas["StepOut"];

export type Place = "done" | "current" | "to_come";

export interface WizardStage {
  stage: string;
  label: string;
  executor: string;
  status: NodeStatus;
  place: Place;
  /** Its latest attempt, if it ran. */
  step: Step | undefined;
}

const DONE: readonly NodeStatus[] = ["passed", "skipped"];

/**
 * The stages in order. The current one is the stage running or waiting; else, once the run ended, the last that ran
 * (where it stopped, or the last done); else the first not done. A stage before it is done, one after it to come.
 */
export function wizardStages(run: Run): WizardStage[] {
  const finished = run.status === "finished";
  const rows = stageRows(run.manifest, run.steps);
  const latest = (stage: string) =>
    run.steps.filter((step) => step.stage_id === stage).sort((a, b) => a.attempt - b.attempt);
  const ran = rows.map((row) => latest(row.stage).length > 0);
  const lastRan = ran.lastIndexOf(true);
  const stages = rows.map((row, index) => {
    const attempts = latest(row.stage);
    const passedOver = finished || index < lastRan;
    return { ...row, status: nodeStatus(attempts, passedOver), step: attempts.at(-1) };
  });
  const active = stages.findIndex((s) => s.status === "running" || s.status === "waiting");
  const firstOpen = stages.findIndex((s) => !DONE.includes(s.status));
  let current = active;
  if (current < 0) current = finished ? lastRan : firstOpen;
  const placeOf = (status: NodeStatus, index: number): Place => {
    if (index === current) return "current";
    if (current < 0) return DONE.includes(status) ? "done" : "to_come";
    return index < current ? "done" : "to_come";
  };
  return stages.map((s, index) => ({ ...s, place: placeOf(s.status, index) }));
}

/** Whether the path is a project's onboarding view, `/projects/<project>/onboarding`. */
export function isOnboardingPath(pathname: string): boolean {
  return /^\/projects\/[^/]+\/onboarding\/?$/.test(pathname);
}
