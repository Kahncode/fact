import { useQueryClient } from "@tanstack/react-query";
import { useNavigate, useRouter } from "@tanstack/react-router";

import { chatsQuery } from "@/api/chat-queries";
import { useAllowed } from "@/lib/access";
import {
  isChatsPath,
  isNew,
  openPopup,
  readPopup,
  writePopup,
  type PopupChat,
} from "@/lib/chat-popup";
import { useNarrow } from "@/lib/narrow";
import { aboutOf } from "@/lib/page-about";

/**
 * Opens a chat over the page (docs/spec/ui-chats.md, A chat over any page): in the popup from 1024 px, full screen
 * below it, where Back returns to the page. A Chats page shows it itself, and so does a page a visitor reads, who has
 * no popup.
 */
export function useShowChat() {
  const navigate = useNavigate();
  const router = useRouter();
  const narrow = useNarrow();
  const { signedIn } = useAllowed();
  return (chat: PopupChat) => {
    const { location, matches } = router.state;
    const onChats = isChatsPath(location.pathname);
    if (signedIn && !narrow && !onChats) {
      openPopup(chat);
      return;
    }
    // a chat over a chat takes its place, so Back still returns to the page under both
    const over = onChats ? location.state.over : narrow ? { about: aboutOf(matches) } : undefined;
    if (over) writePopup({ ...readPopup(), chat });
    const { project, key, about, message } = chat;
    void navigate({
      to: "/projects/$project/chats/$key",
      params: { project, key },
      state: { about, message, over },
      replace: onChats && over !== undefined,
    });
  };
}

/** The chat the person had over the page last, unless it is settled: no list of chats holds it any more. */
export function useLastChat() {
  const client = useQueryClient();
  return async (): Promise<PopupChat | undefined> => {
    const { chat } = readPopup();
    if (!chat || isNew(chat) || !chat.begun) return chat;
    const chats = await client
      .query({ ...chatsQuery(chat.project), staleTime: 0 })
      .catch(() => undefined);
    return !chats || chats.some((each) => each.key === chat.key) ? chat : undefined;
  };
}
