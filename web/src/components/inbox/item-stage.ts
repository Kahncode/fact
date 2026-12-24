import { gateOf, gateStage, type Notification, type RunDetail } from "@/components/inbox/model";

/** The stage and attempt the item is about: its gate's, else the run's latest step's. */
export function stageOf(item: Notification, run: RunDetail | undefined) {
  const gate = gateOf(item);
  const fromGate = gate ? gateStage(gate) : undefined;
  const latest = run?.steps.at(-1);
  const at = fromGate ?? (latest && { stage: latest.stage_id, attempt: latest.attempt });
  if (!at) return undefined;
  const label = run?.manifest?.find((stage) => stage.id === at.stage)?.label ?? at.stage;
  return { label, attempt: at.attempt };
}
