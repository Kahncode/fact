import { readPopup } from "@/lib/chat-popup";

/** The address of the chat open over the page, in the popup; none while it is closed. */
export function chatOver(): string | undefined {
  const { open, chat } = readPopup();
  return open && chat
    ? `/projects/${chat.project}/chats/${encodeURIComponent(chat.key)}`
    : undefined;
}
