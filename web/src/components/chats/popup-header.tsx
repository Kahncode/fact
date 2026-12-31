import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "@tanstack/react-router";
import { useState, type ReactNode } from "react";

import { chatsQuery } from "@/api/chat-queries";
import { CHAT_STATES, chatId, sortChats } from "@/components/chats/model";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { Menu, MenuItem } from "@/components/ui/menu";
import { Popover } from "@/components/ui/popover";
import { StatusDot } from "@/components/ui/status-dot";
import type { ChatHead } from "@/lib/chat-head";
import { isNew, openPopup, type PopupChat } from "@/lib/chat-popup";
import { sameAbout, usePageAbout } from "@/lib/page-about";
import { cn } from "@/lib/utils";

// The popup's header (docs/design/components-product.md, ChatPopup): the chat's title, its project, state and cost, over
// the recent chats it opens; then New chat, Open the chat's page and Close.

/** How many of the chats of every project its menu lists, the newest. */
const RECENT = 8;

function RecentChats({ opened, onPicked }: { opened: PopupChat; onPicked: () => void }) {
  const chats = useQuery(chatsQuery(undefined));
  const current = chatId(opened);
  return (
    <Menu label="Recent chats">
      {sortChats(chats.data ?? [])
        .slice(0, RECENT)
        .map((chat) => {
          const { status, word } = CHAT_STATES[chat.state];
          return (
            <MenuItem
              key={chatId(chat)}
              aria-current={chatId(chat) === current ? "true" : undefined}
              className={cn(chatId(chat) === current && "bg-sage-soft font-medium")}
              onClick={() => {
                onPicked();
                if (chatId(chat) !== current)
                  openPopup({ project: chat.project, key: chat.key, begun: true });
              }}
            >
              <StatusDot status={status} size={8} />
              <span className="min-w-0 flex-1 truncate">{chat.title}</span>
              <span className="text-xs font-normal text-muted-foreground">
                {word.replace("…", "")}
              </span>
            </MenuItem>
          );
        })}
      <div role="separator" className="-mx-1 my-1 h-px bg-border" />
      <MenuItem asChild onClick={onPicked}>
        <Link to="/chats">
          <Icon name="ai" className="text-ink-muted" />
          All chats
        </Link>
      </MenuItem>
    </Menu>
  );
}

/** The line under the title: the chat's project, state and cost. */
function Said({ project, head }: { project: string; head: ChatHead | undefined }) {
  return (
    <span role="status" className="block truncate text-xs text-muted-foreground">
      {[project, head?.said?.word].filter(Boolean).join(" · ")}
      {head?.cost && (
        <>
          {" · "}
          <span className="font-mono">{head.cost}</span>
        </>
      )}
    </span>
  );
}

function Title({
  chat,
  title,
  head,
}: {
  chat: PopupChat;
  title: string;
  head: ChatHead | undefined;
}) {
  const [open, setOpen] = useState(false);
  return (
    <Popover
      open={open}
      onClose={() => {
        setOpen(false);
      }}
      className="w-80"
      rootClassName="min-w-0 flex-1"
      trigger={
        <button
          type="button"
          aria-haspopup="menu"
          aria-expanded={open}
          className="block w-full min-w-0 rounded-md text-left focus-visible:outline-2"
          onClick={() => {
            setOpen(!open);
          }}
        >
          <span className="flex items-center gap-1 text-sm font-medium">
            <span className="truncate">{title}</span>
            <Icon name="picker" className="shrink-0" />
          </span>
          <Said project={chat.project} head={head} />
        </button>
      }
    >
      <RecentChats
        opened={chat}
        onPicked={() => {
          setOpen(false);
        }}
      />
    </Popover>
  );
}

export function PopupHeader({
  chat,
  title,
  head,
  onNew,
  ask,
  onClose,
}: {
  chat: PopupChat;
  title: string;
  head: ChatHead | undefined;
  onNew: () => void;
  /** Wraps New chat, under which it asks for a project on a page of none. */
  ask: (button: ReactNode) => ReactNode;
  onClose: () => void;
}) {
  const navigate = useNavigate();
  const pageAbout = usePageAbout();
  const { project, key, about, message } = chat;
  // a new chat is new already, unless the page is now about something else
  const same = isNew(chat) && sameAbout(about, pageAbout);
  return (
    <header className="flex shrink-0 items-center gap-1 border-b py-2 pr-2 pl-3">
      <Title chat={chat} title={title} head={head} />
      {ask(
        <Button writes variant="secondary" size="sm" disabled={same} onClick={onNew}>
          <Icon name="add" />
          New chat
        </Button>,
      )}
      <Button
        variant="ghost"
        size="icon-sm"
        aria-label="Open the chat's page"
        onClick={() =>
          void navigate({
            to: "/projects/$project/chats/$key",
            params: { project, key },
            state: { about, message },
          })
        }
      >
        <Icon name="fullScreen" />
      </Button>
      <Button variant="ghost" size="icon-sm" aria-label="Close" onClick={onClose}>
        <Icon name="close" />
      </Button>
    </header>
  );
}
