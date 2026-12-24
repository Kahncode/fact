import { createContext, useContext, useEffect } from "react";

// The open chat's title, state and cost in the narrow layout's header (docs/spec/ui-chats.md, On a narrow window): the
// session page says them (`PlanHeader`), and the Chats view, which owns the page's frame, shows them.

export interface ChatHead {
  title: string;
  /** What the session is doing, in its chip's words. */
  state: string;
  cost?: string | undefined;
}

/** The Chats view's setter of the open chat's head; nothing outside it. */
export const ChatHeadContext = createContext<(head: ChatHead | null) => void>(() => undefined);

/** Says the open chat's head for as long as its header is mounted. */
export function useChatHead({ title, state, cost }: ChatHead) {
  const set = useContext(ChatHeadContext);
  useEffect(() => {
    set({ title, state, cost });
    return () => {
      set(null);
    };
  }, [set, title, state, cost]);
}

/** Shows the conversation, at once: what puts words in the composer from the panel can then focus it. */
export const ShowChatContext = createContext<() => void>(() => undefined);
