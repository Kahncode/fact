import { gateStage, type Notification, type RunDetail } from "@/components/inbox/model";

/** The stage and attempt the item is about: its step's, else where its run stands (`stageOf`). */
export function stageAbout(item: Notification, run: RunDetail | undefined) {
  const step = run?.steps.find((s) => s.id === item.step_id);
  return step ? named(run, step.stage_id, step.attempt) : stageOf(item, run);
}

/** Where the item's run stands: its gate's stage and attempt, else the latest step's. */
export function stageOf(item: Notification, run: RunDetail | undefined) {
  const fromGate = item.gate_id ? gateStage(item.gate_id) : undefined;
  const latest = run?.steps.at(-1);
  const at = fromGate ?? (latest && { stage: latest.stage_id, attempt: latest.attempt });
  return at && named(run, at.stage, at.attempt);
}

function named(run: RunDetail | undefined, stageId: string, attempt: number) {
  const label = run?.manifest?.find((stage) => stage.id === stageId)?.label ?? stageId;
  return { label, attempt };
}
