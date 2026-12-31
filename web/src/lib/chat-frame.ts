import { useLocation, useNavigate, useParams, useSearch } from "@tanstack/react-router";
import { createContext, use } from "react";

import { changePopupChat } from "@/lib/chat-popup";
import { asSearch, filterOf } from "@/lib/chats-search";
import type { AboutRef } from "@/lib/page-about";

// Where a chat is shown: on a Chats page, whose address names it, or in the popup, which keeps it itself. A chat reads
// here what it was opened with, and goes from here to another (its own address once started, the chat that continues it).

export interface ChatFrame {
  /** What a button asked of the chat, already going: in its field, for the person to send. */
  message: string | undefined;
  /** What a new chat is about, until its first message. */
  about: AboutRef | undefined;
  dropAbout: () => void;
  /** Show chat `key` in this one's place; `replace`: it is this one's own address. `message`: handed over to it. */
  goTo: (key: string, how?: { replace?: boolean; message?: string | undefined }) => void;
  /** Start another new chat here, from the popup; none on a page, whose New chat opens its own. */
  startNew?: (() => void) | undefined;
}

/** The popup's frame, for the chat in it; none on a page. */
export const PopupFrameContext = createContext<ChatFrame | undefined>(undefined);

export function useChatFrame(project: string): ChatFrame {
  const popup = use(PopupFrameContext);
  const { key } = useParams({ strict: false });
  const { message, about, over } = useLocation({ select: ({ state }) => state });
  const filter = filterOf(useSearch({ strict: false }));
  const navigate = useNavigate();
  if (popup) return popup;
  return {
    message,
    about,
    dropAbout: () => void navigate({ to: ".", search: true, state: { over }, replace: true }),
    goTo: (next, { replace = false, message: handed } = {}) => {
      if (over && key !== undefined)
        changePopupChat({ project, key }, { key: next, about: undefined, message: handed });
      void navigate({
        to: "/projects/$project/chats/$key",
        params: { project, key: next },
        search: asSearch(filter),
        state: { message: handed, over },
        // over a page it keeps the one entry, so Back still returns to the page
        replace: replace || over !== undefined,
      });
    },
  };
}
