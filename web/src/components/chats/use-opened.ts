import { useCallback, useEffect, useState } from "react";

import { useMarkChatRead } from "@/api/chat-queries";
import type { Chat } from "@/components/chats/model";
import { useAllowed } from "@/lib/access";
import type { ChatHead } from "@/lib/chat-head";
import { changePopupChat, readPopup, type PopupChat } from "@/lib/chat-popup";
import { useChatInView } from "@/lib/in-view";

// What a chat in view does, on a Chats page (`ChatsView`) and in the popup over any other (`ChatPopup`): what its header
// says is known to what shows it, it is marked read, and this tab has it in view.

/** What the header of the opened chat, `opened`, says (`ChatHeadContext`), never the chat's opened before it. */
export function useOpenedHead(opened: string | undefined) {
  const [said, setSaid] = useState<{ opened: string | undefined; head: ChatHead | null }>();
  const setHead = useCallback(
    (head: ChatHead | null) => {
      setSaid({ opened, head });
    },
    [opened],
  );
  return { head: said?.opened === opened ? (said?.head ?? undefined) : undefined, setHead };
}

/**
 * The opened chat, as the list has it, is in view: it notifies nobody here, and is marked read whenever it is unread
 * (opened now, or a message came while open). The popup, whose chat it may be, hears that it has had a run.
 */
export function useOpened(
  { project, key }: Pick<PopupChat, "project" | "key">,
  chat: Chat | undefined,
  head: ChatHead | undefined,
) {
  useChatInView(chat?.run_id);
  const begun = chat !== undefined || head?.state !== undefined || head?.ended === true;
  useEffect(() => {
    if (begun && !readPopup().chat?.begun) changePopupChat({ project, key }, { begun });
  }, [project, key, begun]);
  const { write } = useAllowed();
  const read = useMarkChatRead();
  const { mutate } = read;
  const runId = chat?.unread ? chat.run_id : undefined;
  useEffect(() => {
    if (runId && write) mutate(runId);
  }, [runId, write, mutate, chat?.last_at]);
}
