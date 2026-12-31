import { getRouteApi } from "@tanstack/react-router";

import { ChatsView } from "@/components/chats/chats-view";
import { chatsSearch } from "@/lib/chats-search";

// The Chats pages (docs/spec/ui-chats.md, Chats): a project's tab at `/projects/<project>/chats`, the
// chat opened beside the list at `/projects/<project>/chats/<key>` (`new`: a new chat), and Home's at `/chats`, whose
// opened chat is in its search (`?project=&key=`). The filter and the History's search are
// `?filter=your_turn` or `?filter=history&q=` in both.

const projectChats = getRouteApi("/projects/$project/chats");
const projectChat = getRouteApi("/projects/$project/chats/$key");
const homeChats = getRouteApi("/chats");

/** A project's Chats tab, no chat opened. */
export function ProjectChatsPage() {
  const { project } = projectChats.useParams();
  const search = projectChats.useSearch();
  const navigate = projectChats.useNavigate();
  return (
    <ChatsView
      project={project}
      opened={undefined}
      search={search}
      onSearch={(next) => void navigate({ search: next, replace: true })}
      onOpen={(chat, replace = false) =>
        void navigate({
          to: "/projects/$project/chats/$key",
          params: { project, key: chat.key },
          search,
          replace,
        })
      }
    />
  );
}

/** A project's chat, opened beside its Chats list. */
export function ProjectChatPage() {
  const { project, key } = projectChat.useParams();
  const search = projectChat.useSearch();
  const navigate = projectChat.useNavigate();
  return (
    <ChatsView
      project={project}
      opened={{ project, key }}
      search={search}
      onSearch={(next) =>
        void navigate({
          search: next,
          state: true, // what this entry holds stays (`HistoryState`)
          replace: true,
          resetScroll: false,
        })
      }
      onOpen={(chat, replace = false) =>
        void navigate({
          to: "/projects/$project/chats/$key",
          params: { project, key: chat.key },
          search,
          replace,
        })
      }
    />
  );
}

/** Home's Chats tab: every project's chats, the opened one beside them. */
export function HomeChatsPage() {
  const search = homeChats.useSearch();
  const navigate = homeChats.useNavigate();
  const { project, key } = search;
  const listSearch = chatsSearch({ ...search });
  return (
    <ChatsView
      opened={project && key ? { project, key } : undefined}
      search={listSearch}
      onSearch={(next) =>
        void navigate({
          search: { ...next, ...(project && key && { project, key }) },
          replace: true,
        })
      }
      onOpen={(chat, replace = false) =>
        void navigate({
          search: { ...listSearch, project: chat.project, key: chat.key },
          // the same address without the chat: on a narrow window, Back returns to it
          state: project === undefined && !replace ? { listBehind: true } : {},
          replace,
        })
      }
    />
  );
}
