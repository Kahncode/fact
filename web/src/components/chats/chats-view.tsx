import { useQuery } from "@tanstack/react-query";
import { useEffect, type ReactNode } from "react";

import { chatsQuery, useMarkChatRead } from "@/api/chat-queries";
import { projectsQuery } from "@/api/queries";
import { ChatList } from "@/components/chats/chat-list";
import { chatId, type Chat, type ChatFilter } from "@/components/chats/model";
import { NewChatButton, NewChatPicker } from "@/components/chats/new-chat";
import { OpenChat } from "@/components/chats/open-chat";
import { FillMain } from "@/components/fill-main";
import { Empty, ErrorState, Loading, NoMatch } from "@/components/states";
import { PanelHandle } from "@/components/ui/panel-handle";
import { ProjectAccess, useAllowed } from "@/lib/access";
import { chatToOpen, rememberChat } from "@/lib/last-chat";
import { cn } from "@/lib/utils";
import { usePanelWidth, type PanelType } from "@/lib/use-panel-width";

// Chats (docs/spec/11-ui-and-notifications.md, Chats): one view in two scopes, a project's tab (`project`) and Home's
// across projects (no `project`: each row names its project, and New chat asks which). The list is the page's left sidebar
// and the opened chat takes the rest of the window; opening one marks it read for this person, and so does a message arriving while it is open.

/** The list's width, dragged from the window's width its panes sit side by side at (`lg`). */
const LIST_PANEL: PanelType = {
  name: "chat list",
  storageKey: "fact:chat-list-width",
  side: "left",
  minPx: 240,
  maxShare: 0.25,
  defaultShare: 0.18,
};
const SIDE_BY_SIDE_PX = 1024;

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
  /** Open a chat; `replace` when the tab opens it by itself, so Back leaves the tab. */
  onOpen: (chat: OpenedChat, replace?: boolean) => void;
}) {
  const chats = useQuery(chatsQuery(project));
  const sized = usePanelWidth(LIST_PANEL);
  const beside = sized.windowWidth >= SIDE_BY_SIDE_PX;
  const none = chats.data?.length === 0;
  const home = project === undefined;
  const openedId = opened ? chatId(opened) : undefined;
  const openedChat = chats.data?.find((chat) => chatId(chat) === openedId);
  // below the width they sit side by side at, the tab opens on its list
  const next =
    !opened && beside && chats.data ? chatToOpen(project, chats.data, filter) : undefined;
  useEffect(() => {
    if (opened) rememberChat(project, opened);
    else if (next) onOpen({ project: next.project, key: next.key }, true);
  }, [project, opened, next, onOpen]);
  return (
    <FillMain>
      <div
        className="flex min-h-0 shrink-0 flex-col border-b px-4 pt-6 pb-3 lg:border-b-0"
        style={beside ? { width: `${String(sized.width)}px` } : undefined}
      >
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
              none ? (
                opened && <p className="py-6 text-sm text-muted-foreground">So quiet in here.</p>
              ) : (
                <NoMatch title="Nobody's waiting. You're off the hook!" />
              )
            }
          />
        )}
      </div>
      {beside && <PanelHandle name={LIST_PANEL.name} sized={sized} />}
      {opened ? (
        <OpenedAccess home={home} project={opened.project}>
          <OpenedPane opened={opened} chat={openedChat} home={home} />
        </OpenedAccess>
      ) : (
        chats.data &&
        !next && (
          <section
            aria-label="Chat"
            className={cn("flex-1 flex-col justify-center px-4", none ? "flex" : "hidden lg:flex")}
          >
            <Empty title="Sit down for a chat" sketch="cups" size="page">
              The coffee is ready.
            </Empty>
          </section>
        )
      )}
    </FillMain>
  );
}
