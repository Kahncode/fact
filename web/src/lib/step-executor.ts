import type { Schemas } from "@/api/client";

/** Whether an agent ran the step: it has a transcript, and its outputs are the agent's answer. */
export function isAgentStep(step: Schemas["StepOut"]): boolean {
  return step.executor === "agent" || step.transcript_ref !== null;
}
