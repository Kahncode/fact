import type { Schemas } from "@/api/client";

// Where a running turn of a session is (`SessionStatus.phase`), in the words the live turn shows until the agent's
// reply takes its place (docs/spec/ui-chats.md, What a person always knows): "Thinking", unless the turn waits for
// something real, a runner slot, the workspace or the draft. How the agent is started is never said.

export type SessionPhase = Schemas["SessionPhase"];

/** What the live turn says while it is in `phase`. */
export function phaseLabel(phase: SessionPhase | null | undefined): string {
  switch (phase) {
    case "waiting_for_slot":
      return "Waiting for a free runner slot";
    case "preparing_workspace":
      return "Preparing the workspace";
    case "restoring_session":
      return "Restoring the draft";
    default:
      return "Thinking";
  }
}
