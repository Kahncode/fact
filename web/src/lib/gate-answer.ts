// The answer a gate's chat proposes (`fact.core.gates.ProposedAnswer`): its decision and its instructions for the run,
// the session's output, which the person edits and sends to the gate as their own answer.

export interface Proposal {
  decision: "approve" | "reject";
  instructions: string;
}

/** The session's output, when it is a proposed answer; none for anything else. */
export function proposalOf(output: unknown): Proposal | undefined {
  if (typeof output !== "object" || output === null) return undefined;
  const { decision, instructions } = output as Record<string, unknown>;
  if (decision !== "approve" && decision !== "reject") return undefined;
  return { decision, instructions: typeof instructions === "string" ? instructions : "" };
}
