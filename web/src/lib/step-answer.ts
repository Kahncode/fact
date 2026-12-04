import type { Schemas } from "@/api/client";
import type { Agent, Answer } from "@/lib/transcript";

// An agent step's answer, as its Output tab shows it, once the step ended: the structured answer the runner recorded
// as the step's outputs (else the session's last message), its outcome, and the usage recorded on the step (else
// the usage the transcript's events reported last). The transcript itself holds no answer: the harness's result does,
// which the runner records on the step.

type Step = Schemas["StepOut"];

function lastAgentText(root: Agent): string {
  for (let i = root.items.length - 1; i >= 0; i--) {
    const item = root.items[i];
    if (item?.itemType === "text" && item.role === "agent") return item.text;
  }
  return "";
}

function durationMs(step: Step): number | undefined {
  if (!step.started_at || !step.ended_at) return undefined;
  const ms = Date.parse(step.ended_at) - Date.parse(step.started_at);
  return Number.isNaN(ms) ? undefined : ms;
}

/** The step's answer, or undefined while it runs. */
export function stepAnswer(step: Step, root: Agent): Answer | undefined {
  if (step.status !== "finished") return undefined;
  const outputs = step.outputs && Object.keys(step.outputs).length > 0 ? step.outputs : undefined;
  const recorded = step.tokens_in > 0 || step.tokens_out > 0 || step.cost_usd !== null;
  const usage = root.usage;
  const cost = recorded ? step.cost_usd : usage?.costUsd;
  return {
    isError: step.outcome?.startsWith("failed") ?? false,
    outcome: step.outcome ?? "unknown",
    text: outputs ? "" : lastAgentText(root),
    structured: outputs,
    costUsd: cost === null || cost === undefined ? undefined : Number(cost),
    tokensIn: recorded ? step.tokens_in : (usage?.tokensIn ?? 0),
    tokensOut: recorded ? step.tokens_out : (usage?.tokensOut ?? 0),
    turns: (recorded ? step.turns : usage?.turns) ?? undefined,
    durationMs: durationMs(step),
  };
}
