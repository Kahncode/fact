import type { Schemas } from "@/api/client";
import { ANSWER_FIRST } from "@/lib/chat-questions";
import { SAVING } from "@/lib/session-outputs";

// Why a chat's Commit plan is off (docs/spec/ui-chats.md, The composer), in a planning chat or a gate's.

type Session = Schemas["SessionStatus"];

/** Until the agent says its plan is complete. */
export const notComplete = (agent: string) => `The ${agent} has not finished its plan`;

/** Why Commit plan is off, or undefined when the plan may be committed (`ready`); `agent` is what the chat calls it. */
export function commitWhy(
  live: Session | undefined,
  { ready, agent }: { ready: boolean; agent: string },
): string | undefined {
  if (!live) return notComplete(agent);
  if (live.state === "committing") return "The plan is being committed";
  if (live.state !== "waiting") return `The ${agent} is working: wait for its answer`;
  if (live.questions?.length) return ANSWER_FIRST;
  if (ready) return undefined;
  if (live.commit_error != null)
    return `The commit failed: Try again, or ask the ${agent} for a change`;
  return live.saving ? SAVING : notComplete(agent);
}
