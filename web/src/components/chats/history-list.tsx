import { useInfiniteQuery } from "@tanstack/react-query";

import { chatHistoryQuery } from "@/api/chat-queries";
import { ChatRow } from "@/components/chats/chat-row";
import { chatId, type EndedChat } from "@/components/chats/model";
import { Icon } from "@/components/icons";
import { NARROW_LIST } from "@/components/inbox/narrow-row";
import { LoadMore } from "@/components/load-more";
import { Empty, ErrorState, Loading, NoMatch } from "@/components/states";
import { Field, Input } from "@/components/ui/input";
import { useSettled } from "@/lib/use-settled";
import { cn } from "@/lib/utils";

// The Chats list's History (docs/spec/chat-history.md): a search over the chats that ended, then their rows, the newest
// ended first, loaded a page at a time as they scroll. The search is asked once typing stopped.

export function HistoryList({
  project,
  q,
  onSearch,
  opened,
  onOpen,
}: {
  /** The project whose chats are listed; none on Home, every project's. */
  project: string | undefined;
  q: string;
  onSearch: (q: string) => void;
  /** The opened chat's `chatId`. */
  opened: string | undefined;
  onOpen: (chat: EndedChat) => void;
}) {
  const asked = useSettled(q.trim());
  const pages = useInfiniteQuery(chatHistoryQuery(project, asked));
  const chats = pages.data?.pages.flatMap((page) => page.chats) ?? [];
  return (
    <>
      <Field label="Search the chats that ended" hideLabel>
        <Input
          type="search"
          size="sm"
          icon={<Icon name="search" />}
          className="w-full"
          placeholder="Title or message"
          value={q}
          onChange={(event) => {
            onSearch(event.target.value);
          }}
        />
      </Field>
      {pages.isPending && <Loading label="Loading the history…" />}
      {pages.isError && !pages.data && (
        <ErrorState
          message="Could not load the history"
          error={pages.error}
          onRetry={() => void pages.refetch()}
        />
      )}
      {pages.data && chats.length === 0 && !asked && (
        <Empty title="No chats have ended yet." sketch="cups" size="small" />
      )}
      {pages.data && chats.length === 0 && asked && (
        <NoMatch
          title="No chat matches."
          onClear={() => {
            onSearch("");
          }}
        />
      )}
      {chats.length > 0 && (
        <div className="flex min-h-0 flex-col gap-2 overflow-auto">
          <ul aria-label="Chats" className={cn("flex flex-col gap-0.5", NARROW_LIST)}>
            {chats.map((chat) => (
              <ChatRow
                key={chatId(chat)}
                chat={chat}
                showProject={project === undefined}
                opened={chatId(chat) === opened}
                onOpen={() => {
                  onOpen(chat);
                }}
              />
            ))}
          </ul>
          <LoadMore pages={pages} />
        </div>
      )}
    </>
  );
}
