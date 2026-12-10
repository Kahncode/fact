import type { Schemas } from "@/api/client";
import { nodeStatus, stageRows, type NodeStatus } from "@/lib/run-graph";

// The onboarding run as a wizard (docs/spec/11-ui-and-notifications.md, Projects and New project): its stages in order,
// each done, current or to come, from the run's manifest and steps.

type Run = Pick<Schemas["RunDetail"], "manifest" | "steps" | "status">;
type Step = Schemas["StepOut"];

/** `meanwhile`: the Connect a runner stage while it is open, beside the stage the agents are at. */
export type Place = "done" | "current" | "to_come" | "meanwhile";

/** The `onboard` workflow's stage that goes on beside the others, awaited only before `activate`. */
export const CONNECT_STAGE = "connect";
const ACTIVATE_STAGE = "activate";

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
 * Connect a runner goes on beside the others: it is listed just before Activate, the one stage that waits on it, and
 * is `meanwhile` while open, done once answered, never the current one.
 */
export function wizardStages(run: Run): WizardStage[] {
  const others = inOrder(run);
  const row = stageRows(run.manifest, run.steps).find((each) => each.stage === CONNECT_STAGE);
  if (!row) return others;
  const attempts = run.steps
    .filter((step) => step.stage_id === CONNECT_STAGE)
    .sort((a, b) => a.attempt - b.attempt);
  const status = nodeStatus(attempts, run.status === "finished");
  const open = status === "waiting" || status === "running";
  const beside: WizardStage = {
    ...row,
    status,
    step: attempts.at(-1),
    place: open ? "meanwhile" : DONE.includes(status) ? "done" : "to_come",
  };
  const at = others.findIndex((stage) => stage.stage === ACTIVATE_STAGE);
  return at < 0 ? [...others, beside] : [...others.slice(0, at), beside, ...others.slice(at)];
}

function inOrder(run: Run): WizardStage[] {
  const finished = run.status === "finished";
  const rows = stageRows(run.manifest, run.steps).filter((row) => row.stage !== CONNECT_STAGE);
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
