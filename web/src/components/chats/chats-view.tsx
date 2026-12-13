import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";

import { chatsQuery, useMarkChatRead } from "@/api/chat-queries";
import { ChatList } from "@/components/chats/chat-list";
import { chatId, type Chat, type ChatFilter } from "@/components/chats/model";
import { NewChatButton, NewChatPicker } from "@/components/chats/new-chat";
import { OpenChat } from "@/components/chats/open-chat";
import { ErrorState, Loading } from "@/components/states";
import { useAllowed } from "@/lib/access";
import { PAGE_CLASSES } from "@/lib/page";
import { cn } from "@/lib/utils";

// Chats (docs/spec/11-ui-and-notifications.md, Chats): one view in two scopes, a project's tab (`project`) and Home's
// across projects (no `project`: each row names its project, and New chat asks which). The list sits on the left and
// the opened chat beside it; opening one marks it read for this person, and so does a message arriving while it is open.

export interface OpenedChat {
  project: string;
  key: string;
}

/** Marks the opened chat read whenever it is unread in the list (opened now, or a message came while open). */
function useReadWhileOpen(chat: Chat | undefined) {
  const { write } = useAllowed();
  const read = useMarkChatRead();
  const { mutate } = read;
  const runId = chat?.unread ? chat.run_id : undefined;
  useEffect(() => {
    if (runId && write) mutate(runId);
  }, [runId, write, mutate, chat?.last_at]);
}

export function ChatsView({
  project,
  opened,
  filter,
  onFilter,
  onOpen,
}: {
  /** The project whose chats are listed; none on Home, every project's. */
  project?: string | undefined;
  opened: OpenedChat | undefined;
  filter: ChatFilter;
  onFilter: (filter: ChatFilter) => void;
  onOpen: (chat: OpenedChat) => void;
}) {
  const chats = useQuery(chatsQuery(project));
  const home = project === undefined;
  const openedId = opened ? chatId(opened) : undefined;
  const openedChat = chats.data?.find((chat) => chatId(chat) === openedId);
  useReadWhileOpen(openedChat);
  return (
    <main
      className={cn(
        "grid gap-6 py-6 sm:py-8 lg:grid-cols-[300px_minmax(0,1fr)]",
        PAGE_CLASSES.wide,
      )}
    >
      <div className="flex min-h-0 flex-col lg:h-[calc(100vh-170px)]">
        {chats.isPending && <Loading label="Loading the chats…" />}
        {chats.isError && (
          <ErrorState
            message={`Could not load the chats: ${chats.error.message}`}
            onRetry={() => void chats.refetch()}
          />
        )}
        {chats.data && (
          <ChatList
            chats={chats.data}
            showProject={home}
            opened={openedId}
            filter={filter}
            onFilter={onFilter}
            onOpen={(chat) => {
              onOpen({ project: chat.project, key: chat.key });
            }}
            newChat={home ? <NewChatPicker /> : <NewChatButton project={project} />}
            empty={
              filter === "your_turn"
                ? "No chat waits on you."
                : "No chat going. New chat starts one: a planning session for an idea, a problem or a feature."
            }
          />
        )}
      </div>
      {opened ? (
        <OpenChat project={opened.project} chatKey={opened.key} showProject={home} />
      ) : (
        <section
          aria-label="Chat"
          className="hidden items-center justify-center rounded-md border border-dashed text-sm text-ink-muted lg:flex"
        >
          Open a chat from the list, or start a new one.
        </section>
      )}
    </main>
  );
}
