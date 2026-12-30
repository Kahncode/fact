import { useRef, type ReactNode } from "react";

import { ChatRow } from "@/components/chats/chat-row";
import {
  chatId,
  filterChats,
  isYourTurn,
  sortChats,
  type ChatFilter,
  type ListedChat,
} from "@/components/chats/model";
import { Kbd } from "@/components/ui/chip";
import { Heading } from "@/components/ui/heading";
import { Segmented } from "@/components/ui/segmented";
import { NARROW_LIST } from "@/components/inbox/narrow-row";
import { useNarrow } from "@/lib/narrow";
import { useRowKeys } from "@/lib/row-keys";
import { cn } from "@/lib/utils";

// The Chats list (docs/spec/ui-chats.md, Chats): its heading with New chat, the All and Your turn
// filters with their counts, then History without one (`HistoryList`), and the rows, latest message first, so a chat moves to the top whenever either side
// writes; `j`/`k` move through them and Enter opens one. On a narrow window the list
// is the page: its heading is the page's title and the rows one card, with no keys at its foot.

export function ChatList({
  chats,
  showProject,
  opened,
  filter,
  onFilter,
  onOpen,
  newChat,
  empty,
  history,
}: {
  chats: readonly ListedChat[];
  showProject: boolean;
  /** The opened chat's `chatId`. */
  opened: string | undefined;
  filter: ChatFilter;
  onFilter: (filter: ChatFilter) => void;
  onOpen: (chat: ListedChat) => void;
  /** New chat, its button (and on Home its project picker). */
  newChat: ReactNode;
  empty: ReactNode;
  /** The History, in place of the rows under its filter. */
  history: ReactNode;
}) {
  const narrow = useNarrow();
  const list = useRef<HTMLElement>(null);
  useRowKeys("Chats", list);
  const shown = sortChats(filterChats(chats, filter));
  return (
    <section
      ref={list}
      aria-labelledby="chats-heading"
      className="flex min-h-0 flex-1 flex-col gap-2 max-lg:gap-4"
    >
      <div className="flex flex-wrap items-center gap-2">
        {/* the page's h1 while no chat is open; an open chat's title is then */}
        <Heading
          id="chats-heading"
          level={narrow ? "page" : "section"}
          as={opened === undefined ? "h1" : "h2"}
        >
          Chats
        </Heading>
        <span className="ml-auto max-w-full min-w-0">{newChat}</span>
      </div>
      <Segmented
        label="Show"
        segments={[
          { id: "all", label: "All", count: chats.length },
          { id: "your_turn", label: "Your turn", count: chats.filter(isYourTurn).length },
          { id: "history", label: "History" },
        ]}
        value={filter}
        onChange={onFilter}
        compact={!narrow}
        className="self-start"
      />
      {filter === "history" ? (
        history
      ) : shown.length === 0 ? (
        empty
      ) : (
        <ul
          aria-label="Chats"
          className={cn("flex min-h-0 flex-col gap-0.5 overflow-auto", NARROW_LIST)}
        >
          {shown.map((chat) => (
            <ChatRow
              key={chatId(chat)}
              chat={chat}
              showProject={showProject}
              opened={chatId(chat) === opened}
              onOpen={() => {
                onOpen(chat);
              }}
            />
          ))}
        </ul>
      )}
      {!narrow && (
        <p className="mt-auto flex items-center gap-1.5 border-t pt-2 text-xs text-ink-muted">
          <Kbd>j</Kbd>
          <Kbd>k</Kbd> move · <Kbd>c</Kbd> new chat
        </p>
      )}
    </section>
  );
}
