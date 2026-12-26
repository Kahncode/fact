import type { Schemas } from "@/api/client";

// Where a running turn of a session is (`SessionStatus.phase`), in the words the live turn shows until the agent's
// reply takes its place (docs/spec/ui-chats.md, What a person always knows): "Thinking", unless the turn waits for
// something real, a runner slot, the workspace or the draft. A chat being started says "Getting ready" for all that comes before
// its request to the agent. How the agent is started is never said.

export type SessionPhase = Schemas["SessionPhase"];

/** Whether a chat being started has yet to send its agent the request, in `phase`. */
export function isGettingReady(phase: SessionPhase | null | undefined): boolean {
  return phase == null || phase === "preparing_workspace" || phase === "starting_agent";
}

/** What the live turn says while it is in `phase`; `starting`: the chat's first turn, before the agent has its request. */
export function phaseLabel(phase: SessionPhase | null | undefined, starting = false): string {
  if (starting && isGettingReady(phase)) return "Getting ready";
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
