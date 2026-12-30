import type { ChatFilter } from "@/components/chats/model";

// The Chats pages' search (`@/routes/chats`): the filter, `?filter=your_turn` or `?filter=history` with what is searched
// in it, `&q=`, and on Home the chat opened beside the list, `?project=&key=`.

export interface ChatsSearch {
  filter?: "your_turn" | "history";
  /** What the History is searched for. */
  q?: string;
}

export interface HomeChatsSearch extends ChatsSearch {
  project?: string;
  key?: string;
}

function text(value: unknown): string | undefined {
  return typeof value === "string" && value ? value : undefined;
}

export function chatsSearch(search: Record<string, unknown>): ChatsSearch {
  if (search.filter === "your_turn") return { filter: "your_turn" };
  if (search.filter !== "history") return {};
  // the router parses search values as JSON, so a search for `12` arrives as a number
  const q = text(typeof search.q === "number" ? String(search.q) : search.q);
  return { filter: "history", ...(q && { q }) };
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
  return filter === "all" ? {} : { filter };
}
