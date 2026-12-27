// The answer a gate's chat proposes (`fact.core.gates.ProposedAnswer`): its decision and its instructions for the run,
// its proposal's `gate_answer`. Alone, the person sends it to the gate as their own answer, edited or not; with a plan
// that goes on, the commit gives it.

export interface GateAnswer {
  decision: "approve" | "reject";
  instructions: string;
}

/** The proposal's `gate_answer`, when it is one; none for anything else. */
export function asGateAnswer(value: unknown): GateAnswer | undefined {
  if (typeof value !== "object" || value === null) return undefined;
  const { decision, instructions } = value as Record<string, unknown>;
  if (decision !== "approve" && decision !== "reject") return undefined;
  return { decision, instructions: typeof instructions === "string" ? instructions : "" };
}
