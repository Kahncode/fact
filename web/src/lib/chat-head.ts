import { createContext, useContext, useEffect } from "react";

import type { Schemas } from "@/api/client";
import type { ChatState, ChatWord } from "@/lib/chat-state";

// What the open chat's header says (docs/spec/ui-chats.md, The list, On a narrow window): the session page says it
// (`PlanHeader`), and the Chats view, which owns the list and the page's frame, shows it: its state in the chat's row, its
// title, state and cost in the narrow layout's header.

export interface ChatHead {
  title: string;
  /** Where the chat stands, in its chip's words; none until it is read. */
  said?: ChatWord | undefined;
  /** Its state, as the list has it; none before it starts, and until it is read. */
  state?: ChatState | undefined;
  /** What paused it, while its state is `paused`. */
  paused?: Schemas["RunPause"] | null | undefined;
  /** It is settled: `said` is how it ended. */
  ended?: boolean | undefined;
  cost?: string | undefined;
}

/** The Chats view's setter of the open chat's head; nothing outside it. */
export const ChatHeadContext = createContext<(head: ChatHead | null) => void>(() => undefined);

/** Says the open chat's head for as long as its header is mounted. */
export function useChatHead({ title, said, state, paused, ended, cost }: ChatHead) {
  const set = useContext(ChatHeadContext);
  const { status, word, pulse } = said ?? {};
  useEffect(() => {
    set({
      title,
      said: status && word ? { status, word, pulse } : undefined,
      state,
      paused,
      ended,
      cost,
    });
    return () => {
      set(null);
    };
  }, [set, title, status, word, pulse, state, paused, ended, cost]);
}

/** Shows the conversation, at once: what puts words in the composer from the panel can then focus it. */
export const ShowChatContext = createContext<() => void>(() => undefined);
