import type { Schemas } from "@/api/client";

// Where a running turn of a session is (`SessionStatus.phase`), in the words the live turn shows until the agent's
// reply takes its place: from the slot the run waits for to the checkpoint after the reply.

export type SessionPhase = Schemas["SessionPhase"];

/** What the live turn says while it is in `phase`; `agent` names who answers (Planner, Agent). */
export function phaseLabel(phase: SessionPhase | null | undefined, agent: string): string {
  const who = agent.toLowerCase();
  switch (phase) {
    case "waiting_for_slot":
      return "Waiting for a free runner slot";
    case "preparing_workspace":
      return "Preparing the workspace";
    case "restoring_session":
      return `Restoring the ${who}'s session`;
    case "starting_agent":
      return `Starting the ${who}`;
    case "requesting":
      return "Waiting for the first words";
    case "answering":
      return "Writing";
    case "checkpointing":
      return "Saving the changes";
    default:
      return "Thinking";
  }
}
