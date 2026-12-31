import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState, type ReactNode } from "react";

import { latestConversation, OpenedChatContext } from "@/api/conversation-queries";
import { followChat, restoreChat } from "@/api/saved-chats";
import { useStartedChat } from "@/api/started-chats";
import { chatId } from "@/components/chats/model";
import { canSaveChats } from "@/lib/chat-store";
import { NEW_CHAT } from "@/lib/chats";
import { UnsentChatContext } from "@/lib/unsent";

/**
 * The opened chat's page, `children`, drawn once what the device saved of the chat is in the cache (a few milliseconds,
 * with nothing in its place), and saved again as it is read. A chat the cache still holds, or that was just started here,
 * draws at once.
 */
export function SavedChat({
  project,
  chatKey,
  children,
}: {
  project: string;
  chatKey: string;
  children: ReactNode;
}) {
  const client = useQueryClient();
  const started = useStartedChat(chatKey) !== undefined;
  // a new chat has no task yet
  const chat = useMemo(
    () =>
      chatKey === NEW_CHAT
        ? undefined
        : { id: chatId({ project, key: chatKey }), project, key: chatKey },
    [project, chatKey],
  );
  const id = chat?.id;
  const [opened, setOpened] = useState<{ project: string; chatKey: string; ready: boolean }>();
  let ready = opened?.ready ?? false;
  if (opened?.project !== project || opened.chatKey !== chatKey) {
    ready =
      started ||
      !canSaveChats() ||
      id === undefined ||
      latestConversation(client, id) !== undefined;
    setOpened({ project, chatKey, ready });
  }
  useEffect(() => {
    if (!chat || !canSaveChats()) return;
    // drawn before, and hidden for so long that the cache let go of it (the popup, closed): put back as well
    if (ready && latestConversation(client, chat.id)) return;
    let left = false;
    void restoreChat(client, chat).then(() => {
      if (!left) setOpened({ project: chat.project, chatKey: chat.key, ready: true });
    });
    return () => {
      left = true;
    };
  }, [client, chat, ready]);
  useEffect(() => (chat ? followChat(client, chat) : undefined), [client, chat]);
  return (
    <OpenedChatContext value={id}>
      <UnsentChatContext value={chatId({ project, key: chatKey })}>
        {ready && children}
      </UnsentChatContext>
    </OpenedChatContext>
  );
}
