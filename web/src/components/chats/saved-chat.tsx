import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState, type ReactNode } from "react";

import { latestConversation, OpenedChatContext } from "@/api/conversation-queries";
import { followChat, restoreChat } from "@/api/saved-chats";
import { useStartedChat } from "@/api/started-chats";
import { chatId } from "@/components/chats/model";
import { canSaveChats } from "@/lib/chat-store";
import { EDIT_CHAT, isEditKey, NEW_CHAT } from "@/lib/chats";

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
  // these two addresses name no task: a new chat, and the project's current AI edit until it goes to its own
  const chat = useMemo(
    () =>
      chatKey === NEW_CHAT || chatKey === EDIT_CHAT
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
      // the page at `edit` stays as it goes to its own address
      (opened?.chatKey === EDIT_CHAT && opened.project === project && isEditKey(chatKey)) ||
      latestConversation(client, id) !== undefined;
    setOpened({ project, chatKey, ready });
  }
  useEffect(() => {
    if (!chat || ready) return;
    let left = false;
    void restoreChat(client, chat).then(() => {
      if (!left) setOpened({ project: chat.project, chatKey: chat.key, ready: true });
    });
    return () => {
      left = true;
    };
  }, [client, chat, ready]);
  useEffect(() => (chat ? followChat(client, chat) : undefined), [client, chat]);
  return <OpenedChatContext value={id}>{ready && children}</OpenedChatContext>;
}
