import type { Schemas } from "@/api/client";
import { SAVING } from "@/lib/chat-commit";
import { holdsNothing, type OpenChat } from "@/lib/open-chat";

// End chat (docs/spec/planning-sessions.md, End chat): when a chat that has nothing to write or send may end, and
// whether its agent offers it, which makes it the composer's main action.

type Session = Schemas["SessionStatus"];

export interface ChatEnd {
  /** The agent offers it, with nothing asked: the main button, in the commit's place. */
  offered: boolean;
  /** Why it is off; undefined when the person may end the chat. */
  why: string | undefined;
}

/**
 * Whether the chat may end now; none while it holds something or its agent works. `live`: its session, none for a
 * draft. `stale`: a message was sent since it was read. `ending`: the person ended it, and its run stops.
 */
export function endOf(
  chat: OpenChat,
  live: Session | undefined,
  stale: boolean,
  ending: boolean,
): ChatEnd | undefined {
  if (!holdsNothing(chat)) return undefined;
  const working = live && (live.state !== "waiting" || live.queued != null || stale);
  if (working && !ending) return undefined;
  return {
    offered: chat.proposal?.end_chat === true && !chat.asks,
    why: live?.saving ? SAVING : undefined,
  };
}
