import type { ChatFilter } from "@/components/chats/model";

// The Chats pages' search (`@/routes/chats`): the Your turn filter, `?filter=your_turn`, and on Home the chat opened
// beside the list, `?project=&key=`.

export interface ChatsSearch {
  filter?: "your_turn";
}

export interface HomeChatsSearch extends ChatsSearch {
  project?: string;
  key?: string;
}

function text(value: unknown): string | undefined {
  return typeof value === "string" && value ? value : undefined;
}

export function chatsSearch(search: Record<string, unknown>): ChatsSearch {
  return search.filter === "your_turn" ? { filter: "your_turn" } : {};
}

export function homeChatsSearch(search: Record<string, unknown>): HomeChatsSearch {
  const project = text(search.project);
  const key = text(search.key);
  return { ...chatsSearch(search), ...(project && key && { project, key }) };
}

export function filterOf(search: ChatsSearch): ChatFilter {
  return search.filter ?? "all";
}

export function asSearch(filter: ChatFilter): ChatsSearch {
  return filter === "your_turn" ? { filter } : {};
}
