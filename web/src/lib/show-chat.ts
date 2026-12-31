import { useQueryClient } from "@tanstack/react-query";
import { useNavigate, useRouter } from "@tanstack/react-router";

import { chatsQuery } from "@/api/chat-queries";
import { useAllowed } from "@/lib/access";
import {
  isChatsPath,
  isNew,
  keepChat,
  openPopup,
  readPopup,
  type PopupChat,
} from "@/lib/chat-popup";
import { NEW_CHAT } from "@/lib/chats";
import { useNarrow } from "@/lib/narrow";
import { pageOf } from "@/lib/page-about";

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
    const over = onChats ? location.state.over : narrow ? pageOf(matches) : undefined;
    if (over) keepChat(chat);
    const { project, key, about } = chat;
    void navigate({
      to: "/projects/$project/chats/$key",
      params: { project, key },
      state: { about, over },
      replace: onChats && over !== undefined,
    });
  };
}

/** Whether `chat` is still what the person looks at, with nothing typed. */
function isUntouched(chat: PopupChat, pathname: string): boolean {
  const { open, chat: now } = readPopup();
  if (now?.project !== chat.project || now.key !== chat.key) return false;
  if (!open && !isChatsPath(pathname)) return false;
  const field = document.activeElement;
  return !(field instanceof HTMLTextAreaElement && field.value !== "");
}

/**
 * Opens the chat of the page's project the person had over a page last, or a new one about the page. It opens at once: only then is it asked
 * whether it is settled (no list of chats holds it any more), and a settled one gives way to a new one, unless the
 * person typed in it or left it meanwhile.
 */
export function useShowLastChat() {
  const client = useQueryClient();
  const router = useRouter();
  const show = useShowChat();
  return async () => {
    const { project, about } = pageOf(router.state.matches);
    if (project === undefined) return; // a page of no project has no chat over it to open
    const fresh = { project, key: NEW_CHAT, about };
    const chat = readPopup().last?.[project];
    show(chat ?? fresh);
    if (!chat || isNew(chat) || !chat.begun) return;
    const chats = await client
      .query({ ...chatsQuery(chat.project), staleTime: 0 })
      .catch(() => undefined);
    if (!chats || chats.some((each) => each.key === chat.key)) return;
    if (isUntouched(chat, router.state.location.pathname)) show(fresh);
  };
}
