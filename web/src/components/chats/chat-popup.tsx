import { useQuery } from "@tanstack/react-query";
import { useLocation } from "@tanstack/react-router";
import { Activity, useEffect, useRef, useState, type KeyboardEvent } from "react";

import { chatsQuery } from "@/api/chat-queries";
import { ChatAccess } from "@/components/chats/chat-access";
import { chatId, type Chat } from "@/components/chats/model";
import { useNewOver } from "@/components/chats/new-over";
import { OpenChat } from "@/components/chats/open-chat";
import { PopupHeader } from "@/components/chats/popup-header";
import { useOpened, useOpenedHead } from "@/components/chats/use-opened";
import { ChatHeadContext, type ChatHead } from "@/lib/chat-head";
import { PopupFrameContext, type ChatFrame } from "@/lib/chat-frame";
import {
  changePopupChat,
  closePopup,
  isChatsPath,
  isNew,
  takeFocus,
  usePopup,
  type PopupChat,
} from "@/lib/chat-popup";
import { InPopupContext, useNarrow } from "@/lib/narrow";

// A chat over the page, from 1024 px (docs/spec/ui-chats.md, A chat over any page; docs/design/components-product.md,
// ChatPopup): the chat of a narrow window (`OpenChat`, laid out by `useNarrowChat`), under a header of its own. The
// shell holds it, so going from page to page never mounts it again. Closed, on the Chats pages and on a narrow window it
// is an `Activity` hidden: what was typed stays, and it reads nothing and has nothing in view.

/** The header's chats icon, which opens and closes the popup and takes the focus back. */
export const CHATS_ICON_ID = "chats-icon";

function close() {
  closePopup();
  document.getElementById(CHATS_ICON_ID)?.focus();
}

/** Escape closes the popup, unless something open in it (a menu, a sheet, the commands) takes it. */
function onEscape(event: KeyboardEvent<HTMLElement>) {
  if (event.key !== "Escape" || event.defaultPrevented) return;
  const popup = event.currentTarget;
  if (!popup.contains(event.target as Node)) return; // a sheet or a dialog, elsewhere in the page
  if (popup.querySelector("[data-popover], textarea[aria-expanded='true']")) return;
  close();
}

/** Opened by the person, the focus goes to the message field, once there is one they may write in. */
function useFocusField() {
  const top = useRef<HTMLDivElement>(null);
  const waits = useRef(false);
  useEffect(() => {
    const popup = top.current?.closest<HTMLElement>("[role='dialog']");
    const asked = takeFocus();
    if (!popup || (!asked && !waits.current)) return;
    waits.current = false;
    if (!asked && document.activeElement !== popup) return; // the person moved on
    const field = popup.querySelector<HTMLElement>("textarea:enabled");
    (field ?? popup).focus();
    waits.current = !field;
  });
  return top;
}

/** The chat, under its own project's access: the page behind may be another's. */
function Shown({
  chat,
  listed,
  head,
}: {
  chat: PopupChat;
  listed: Chat | undefined;
  head: ChatHead | undefined;
}) {
  useOpened(chat, listed, head);
  const top = useFocusField();
  return (
    <div ref={top} className="contents">
      <OpenChat project={chat.project} chatKey={chat.key} showProject={false} />
    </div>
  );
}

function frameOf(chat: PopupChat, startNew: () => void): ChatFrame {
  return {
    message: chat.message,
    about: chat.about,
    dropAbout: () => {
      changePopupChat(chat, { about: undefined });
    },
    goTo: (key, { message } = {}) => {
      changePopupChat(chat, { key, about: undefined, message });
    },
    startNew,
  };
}

function Popup({ chat }: { chat: PopupChat }) {
  const { project, key } = chat;
  const chats = useQuery({ ...chatsQuery(project), enabled: !isNew(chat) });
  const listed = chats.data?.find((each) => each.key === key);
  const { head, setHead } = useOpenedHead(chatId(chat));
  const { start, ask } = useNewOver();
  const title = head?.title ?? listed?.title ?? (isNew(chat) ? "New chat" : "Chat");
  return (
    <section
      role="dialog"
      aria-label={title}
      tabIndex={-1}
      onKeyDown={onEscape}
      className="fixed top-26 right-5 z-40 flex h-150 max-h-[calc(100dvh-7.75rem)] w-100 flex-col overflow-hidden rounded-md border bg-card text-card-foreground shadow-popover outline-none"
    >
      <PopupHeader chat={chat} title={title} head={head} onNew={start} ask={ask} onClose={close} />
      <PopupFrameContext value={frameOf(chat, start)}>
        <InPopupContext value>
          <ChatHeadContext value={setHead}>
            <ChatAccess project={project}>
              <Shown chat={chat} listed={listed} head={head} />
            </ChatAccess>
          </ChatHeadContext>
        </InPopupContext>
      </PopupFrameContext>
    </section>
  );
}

export function ChatPopup() {
  const { open, chat } = usePopup();
  const { pathname } = useLocation();
  const narrow = useNarrow();
  const shown = open && !narrow && !isChatsPath(pathname);
  const [met, setMet] = useState(false); // drawn once it was shown: never on a phone
  if (shown && !met) setMet(true);
  if (!chat || (!shown && !met)) return null;
  return (
    <Activity mode={shown ? "visible" : "hidden"}>
      <Popup chat={chat} />
    </Activity>
  );
}
