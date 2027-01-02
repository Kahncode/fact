import type { ReactNode } from "react";

import type { ChatSource, Rest } from "@/components/plan/chat-source";
import { EndChatButton } from "@/components/plan/session-actions";
import type { SessionModel } from "@/components/plan/use-session";
import { endOf } from "@/lib/end-chat";
import type { OpenChat } from "@/lib/open-chat";

interface EndChatPart {
  /** Where the chat stands once its run ended; none while it goes. */
  rest: Rest | undefined;
  /** Its row of `⋯`, while the chat may end. */
  row: ReactNode;
  /** The composer's main action, when the agent offers it. */
  offer: { buttons: () => ReactNode; off: boolean } | undefined;
}

/** End chat on the page of a chat (`lib/end-chat`): while its run waits for the person, or once it is a draft. */
export function endChatPart(
  { end: action, rest: restOf }: ChatSource,
  { run, going, live, stale }: SessionModel,
  chat: OpenChat,
): EndChatPart {
  const rest = !going && run ? restOf(run) : undefined;
  const mayEnd = going ? live !== undefined : rest === "draft";
  const end =
    action && mayEnd ? endOf(chat, going ? live : undefined, stale, action.isPending) : undefined;
  if (!action || !end) return { rest, row: undefined, offer: undefined };
  const button = (main: boolean) => <EndChatButton end={action} why={end.why} main={main} />;
  return {
    rest,
    row: button(false),
    offer: end.offered ? { buttons: () => button(true), off: end.why !== undefined } : undefined,
  };
}
