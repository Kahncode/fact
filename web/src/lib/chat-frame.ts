import { useLocation, useNavigate, useParams, useSearch } from "@tanstack/react-router";
import { createContext, use } from "react";

import { changePopupChat } from "@/lib/chat-popup";
import { asSearch, filterOf } from "@/lib/chats-search";
import type { AboutRef } from "@/lib/page-about";

// Where a chat is shown: on a Chats page, whose address names it, or in the popup, which keeps it itself. A chat reads
// here what it was opened with, and goes from here to another (its own address once started, the chat that continues it).

export interface ChatFrame {
  /** What a new chat is about, until its first message. */
  about: AboutRef | undefined;
  dropAbout: () => void;
  /** Show chat `key` in this one's place. */
  goTo: (key: string) => void;
  /** Start another new chat here, from the popup; none on a page, whose New chat opens its own. */
  startNew?: (() => void) | undefined;
}

/** The popup's frame, for the chat in it; none on a page. */
export const PopupFrameContext = createContext<ChatFrame | undefined>(undefined);

export function useChatFrame(project: string): ChatFrame {
  const popup = use(PopupFrameContext);
  const { key } = useParams({ strict: false });
  const { about, over } = useLocation({ select: ({ state }) => state });
  const filter = filterOf(useSearch({ strict: false }));
  const navigate = useNavigate();
  if (popup) return popup;
  return {
    about,
    dropAbout: () => void navigate({ to: ".", search: true, state: { over }, replace: true }),
    goTo: (next) => {
      if (over && key !== undefined)
        changePopupChat({ project, key }, { key: next, about: undefined });
      void navigate({
        to: "/projects/$project/chats/$key",
        params: { project, key: next },
        search: asSearch(filter),
        state: { over },
        // over a page it keeps the one entry, so Back still returns to the page
        replace: over !== undefined,
      });
    },
  };
}
