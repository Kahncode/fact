import { useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";

import { chatsQuery, useMarkChatRead } from "@/api/chat-queries";
import { projectsQuery } from "@/api/queries";
import { ChatList } from "@/components/chats/chat-list";
import { HistoryList } from "@/components/chats/history-list";
import { chatId, followHeader, type Chat } from "@/components/chats/model";
import { NewChatButton, NewChatPicker } from "@/components/chats/new-chat";
import { OpenChat } from "@/components/chats/open-chat";
import { FillMain } from "@/components/fill-main";
import { Empty, ErrorState, Loading, NoMatch } from "@/components/states";
import { PanelHandle } from "@/components/ui/panel-handle";
import { ProjectAccess, useAllowed } from "@/lib/access";
import { ChatHeadContext, type ChatHead } from "@/lib/chat-head";
import { asSearch, filterOf, type ChatsSearch } from "@/lib/chats-search";
import { useChatInView } from "@/lib/in-view";
import { chatToOpen, rememberChat } from "@/lib/last-chat";
import { useNarrow, useNarrowFrame } from "@/lib/narrow";
import { usePanelWidth, type PanelType } from "@/lib/use-panel-width";

// Chats (docs/spec/ui-chats.md, Chats): one view in two scopes, a project's tab (`project`) and Home's
// across projects (no `project`: each row names its project, and New chat asks which). The list is the page's left sidebar
// and the opened chat takes the rest of the window; opening one marks it read for this person, and so does a message arriving while it is open.
// The open chat's row, its place in Your turn and that count follow its header at once (`followHeader`), with no request.
// On a narrow window (On a narrow window) the list and the opened chat never share it: the list is the page, and a chat
// opens in its place, with Back.

/** The list's width, dragged from `lg`, where the panes sit side by side. */
const LIST_PANEL: PanelType = {
  name: "chat list",
  storageKey: "fact:chat-list-width",
  side: "left",
  minPx: 240,
  maxShare: 0.25,
  defaultShare: 0.18,
};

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

/** The opened chat and its read mark, under its project's access; on a narrow window, a detail page of the list. */
function OpenedPane({
  opened,
  chat,
  head,
  home,
}: {
  opened: OpenedChat;
  chat: Chat | undefined;
  head: ChatHead | undefined;
  home: boolean;
}) {
  useReadWhileOpen(chat);
  useChatInView(chat?.run_id);
  const { project } = opened;
  useNarrowFrame({
    back: home
      ? { label: "Chats", to: "/chats", inPlace: true }
      : { label: "Chats", to: "/projects/$project/chats", params: { project } },
    line: project,
    title: head?.title ?? chat?.title, // the list knows it while the chat loads
    state: head?.said?.word,
    cost: head?.cost,
    bottomBar: false,
  });
  return <OpenChat project={project} chatKey={opened.key} showProject={home} />;
}

/** What the header of the opened chat, `opened`, says (`ChatHeadContext`), never the chat's opened before it. */
function useOpenedHead(opened: string | undefined) {
  const [said, setSaid] = useState<{ opened: string | undefined; head: ChatHead | null }>();
  const setHead = useCallback(
    (head: ChatHead | null) => {
      setSaid({ opened, head });
    },
    [opened],
  );
  return { head: said?.opened === opened ? (said?.head ?? undefined) : undefined, setHead };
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
  search,
  onSearch,
  onOpen,
}: {
  /** The project whose chats are listed; none on Home, every project's. */
  project?: string | undefined;
  opened: OpenedChat | undefined;
  /** The filter, and what its History is searched for. */
  search: ChatsSearch;
  onSearch: (search: ChatsSearch) => void;
  /** Open a chat; `replace` when the tab opens it by itself, so Back leaves the tab. */
  onOpen: (chat: OpenedChat, replace?: boolean) => void;
}) {
  const filter = filterOf(search);
  const chats = useQuery(chatsQuery(project));
  const sized = usePanelWidth(LIST_PANEL);
  const beside = !useNarrow();
  const none = chats.data?.length === 0;
  const home = project === undefined;
  const openedId = opened ? chatId(opened) : undefined;
  const { head, setHead } = useOpenedHead(openedId);
  const listed = useMemo(
    () => followHeader(chats.data ?? [], openedId, head),
    [chats.data, openedId, head],
  );
  const openedChat = chats.data?.find((chat) => chatId(chat) === openedId);
  // on a narrow window the tab opens on its list, and History opens none by itself (`chatToOpen`)
  const next =
    !opened && beside && chats.data ? chatToOpen(project, chats.data, filter) : undefined;
  useEffect(() => {
    if (opened) rememberChat(project, opened);
    else if (next) onOpen({ project: next.project, key: next.key }, true);
  }, [project, opened, next, onOpen]);
  const open = (chat: OpenedChat) => {
    onOpen({ project: chat.project, key: chat.key });
  };
  return (
    <FillMain fillsNarrow={opened !== undefined}>
      {(beside || !opened) && (
        <div
          className="flex min-h-0 shrink-0 flex-col px-4 pt-6 pb-3 max-lg:pb-6"
          style={beside ? { width: `${String(sized.width)}px` } : undefined}
        >
          {chats.isPending && <Loading label="Loading the chats…" />}
          {chats.isError && (
            <ErrorState
              message="Could not load the chats"
              error={chats.error}
              onRetry={() => void chats.refetch()}
            />
          )}
          {chats.data && (
            <ChatList
              chats={listed}
              showProject={home}
              opened={openedId}
              filter={filter}
              onFilter={(next) => {
                onSearch(asSearch(next));
              }}
              onOpen={open}
              newChat={home ? <NewChatPicker /> : <NewChatButton project={project} shortcut />}
              history={
                <HistoryList
                  project={project}
                  q={search.q ?? ""}
                  onSearch={(q) => {
                    onSearch({ filter: "history", ...(q && { q }) });
                  }}
                  opened={openedId}
                  onOpen={open}
                />
              }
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
      )}
      {beside && <PanelHandle name={LIST_PANEL.name} sized={sized} />}
      {opened ? (
        <OpenedAccess home={home} project={opened.project}>
          <ChatHeadContext value={setHead}>
            <OpenedPane opened={opened} chat={openedChat} head={head} home={home} />
          </ChatHeadContext>
        </OpenedAccess>
      ) : (
        chats.data &&
        !next &&
        // on a narrow window it comes under the list: only when that draws nothing, which History never does
        (beside || (none && filter !== "history")) && (
          <section aria-label="Chat" className="flex flex-1 flex-col justify-center px-4">
            <Empty title="Sit down for a chat" sketch="cups" size="page">
              The coffee is ready.
            </Empty>
          </section>
        )
      )}
    </FillMain>
  );
}
