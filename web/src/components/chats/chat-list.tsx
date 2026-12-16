import { useRef, type ReactNode } from "react";

import { ChatRow } from "@/components/chats/chat-row";
import {
  chatId,
  filterChats,
  isYourTurn,
  sortChats,
  type Chat,
  type ChatFilter,
} from "@/components/chats/model";
import { Kbd } from "@/components/ui/chip";
import { Heading } from "@/components/ui/heading";
import { Segmented } from "@/components/ui/segmented";
import { useRowKeys } from "@/lib/row-keys";

// The Chats list (docs/spec/11-ui-and-notifications.md, Chats): its heading with New chat, the All and Your turn
// filters with their counts, and the rows, latest message first, so a chat moves to the top whenever either side
// writes; `j`/`k` move through them and Enter opens one.

export function ChatList({
  chats,
  showProject,
  opened,
  filter,
  onFilter,
  onOpen,
  newChat,
  empty,
}: {
  chats: readonly Chat[];
  showProject: boolean;
  /** The opened chat's `chatId`. */
  opened: string | undefined;
  filter: ChatFilter;
  onFilter: (filter: ChatFilter) => void;
  onOpen: (chat: Chat) => void;
  /** New chat, its button (and on Home its project picker). */
  newChat: ReactNode;
  empty: ReactNode;
}) {
  const list = useRef<HTMLUListElement>(null);
  useRowKeys("Chats", list);
  const shown = sortChats(filterChats(chats, filter));
  return (
    <section aria-labelledby="chats-heading" className="flex min-h-0 flex-1 flex-col gap-2">
      <div className="flex items-center gap-2">
        {/* the page's h1 while no chat is open; an open chat's title is then */}
        <Heading id="chats-heading" level="section" as={opened === undefined ? "h1" : "h2"}>
          Chats
        </Heading>
        <span className="ml-auto">{newChat}</span>
      </div>
      <Segmented
        label="Show"
        segments={[
          { id: "all", label: "All", count: chats.length },
          { id: "your_turn", label: "Your turn", count: chats.filter(isYourTurn).length },
        ]}
        value={filter}
        onChange={onFilter}
        className="self-start"
      />
      {shown.length === 0 ? (
        <div className="py-6 text-sm text-ink-muted">{empty}</div>
      ) : (
        <ul ref={list} aria-label="Chats" className="flex min-h-0 flex-col gap-0.5 overflow-auto">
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
      <p className="mt-auto flex items-center gap-1.5 border-t pt-2 text-xs text-ink-muted">
        <Kbd>j</Kbd>
        <Kbd>k</Kbd> move · <Kbd>c</Kbd> new chat
      </p>
    </section>
  );
}
