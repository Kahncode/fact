import {
  chatId,
  filterChats,
  isYourTurn,
  sortChats,
  type Chat,
  type ChatFilter,
} from "@/components/chats/model";
import { EDIT_CHAT, NEW_CHAT } from "@/lib/chats";

// The chat the Chats tab comes back to (docs/spec/ui-chats.md, Chats): the last one opened there, kept in
// the browser (localStorage) per scope, a project's tab or Home's.

function storageKey(project: string | undefined): string {
  return project === undefined ? "fact:last-chat" : `fact:last-chat:${project}`;
}

/** Remember the opened chat; one before its first message is none yet. */
export function rememberChat(scope: string | undefined, chat: Pick<Chat, "project" | "key">): void {
  if (chat.key === NEW_CHAT || chat.key === EDIT_CHAT) return;
  try {
    localStorage.setItem(storageKey(scope), chatId(chat));
  } catch {
    // no storage: the tab opens its default chat
  }
}

function remembered(scope: string | undefined): string | null {
  try {
    return localStorage.getItem(storageKey(scope));
  } catch {
    return null;
  }
}

/**
 * The chat the tab opens by itself: the last one opened while it is still listed, else the newest that is your turn,
 * else the newest. The History opens none.
 */
export function chatToOpen(
  scope: string | undefined,
  chats: readonly Chat[],
  filter: ChatFilter,
): Chat | undefined {
  if (filter === "history") return undefined;
  const listed = sortChats(filterChats(chats, filter));
  const last = remembered(scope);
  return listed.find((chat) => chatId(chat) === last) ?? listed.find(isYourTurn) ?? listed[0];
}
