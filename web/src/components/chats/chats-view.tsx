import { useQuery } from "@tanstack/react-query";
import { useEffect, type ReactNode } from "react";

import { chatsQuery, useMarkChatRead } from "@/api/chat-queries";
import { projectsQuery } from "@/api/queries";
import { ChatList } from "@/components/chats/chat-list";
import { chatId, type Chat, type ChatFilter } from "@/components/chats/model";
import { NewChatButton, NewChatPicker } from "@/components/chats/new-chat";
import { OpenChat } from "@/components/chats/open-chat";
import { ErrorState, Loading } from "@/components/states";
import { ProjectAccess, useAllowed } from "@/lib/access";
import { PAGE_CLASSES } from "@/lib/page";
import { cn } from "@/lib/utils";

// Chats (docs/spec/11-ui-and-notifications.md, Chats): one view in two scopes, a project's tab (`project`) and Home's
// across projects (no `project`: each row names its project, and New chat asks which). The list sits on the left and
// the opened chat beside it; opening one marks it read for this person, and so does a message arriving while it is open.

export interface OpenedChat {
  project: string;
  key: string;
}

/**
 * The opened chat as its project's role sees it: on Home, which lists every readable project's chats, that project's
 * own access (a viewer's chat opens read only, nothing marked read); in a project's tab, the shell's.
 */
function OpenedAccess({
  home,
  project,
  children,
}: {
  home: boolean;
  /** The opened chat's project. */
  project: string;
  children: ReactNode;
}) {
  const projects = useQuery({ ...projectsQuery, enabled: home });
  if (!home) return <>{children}</>;
  const access = projects.data?.find((known) => known.name === project)?.access;
  return <ProjectAccess access={access}>{children}</ProjectAccess>;
}

/** The opened chat and its read mark, under its project's access. */
function OpenedPane({
  opened,
  chat,
  home,
}: {
  opened: OpenedChat;
  chat: Chat | undefined;
  home: boolean;
}) {
  useReadWhileOpen(chat);
  return <OpenChat project={opened.project} chatKey={opened.key} showProject={home} />;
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
        <OpenedAccess home={home} project={opened.project}>
          <OpenedPane opened={opened} chat={openedChat} home={home} />
        </OpenedAccess>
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
