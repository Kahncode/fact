import type { Schemas } from "@/api/client";
import type { Status } from "@/lib/status";

// What a Chats row says (docs/spec/ui-chats.md, Chats): each state's status dot and word, the order
// (latest message first, so a chat moves up whenever either side writes), and the filters with their counts.

export type Chat = Schemas["ChatOut"];
export type ChatState = Chat["state"];
export type ChatFilter = "all" | "your_turn";

export const CHAT_STATES: Record<ChatState, { status: Status; word: string; pulse?: boolean }> = {
  answering: { status: "running", word: "Answering…", pulse: true },
  your_turn: { status: "waiting", word: "Your turn" },
  ready_to_commit: { status: "passed", word: "Ready to commit" },
  ready_for_pr: { status: "passed", word: "Ready for PR" },
  in_review: { status: "waiting", word: "In review" },
  draft: { status: "queued", word: "Draft" },
};

/** The tag naming a chat's workflow. */
export function workflowTag(chat: Pick<Chat, "workflow">): string {
  if (chat.workflow === "edit") return "AI edit";
  if (chat.workflow === "improve") return "improve";
  return chat.workflow === "gate" ? "gate" : "plan";
}

/** The chats, latest message first. */
export function sortChats(chats: readonly Chat[]): Chat[] {
  return [...chats].sort((a, b) => Date.parse(b.last_at) - Date.parse(a.last_at));
}

/** Whether the chat waits on the person (the Your turn filter, the tab's count). */
export function isYourTurn(chat: Pick<Chat, "state">): boolean {
  return chat.state === "your_turn";
}

export function filterChats(chats: readonly Chat[], filter: ChatFilter): Chat[] {
  return filter === "your_turn" ? chats.filter(isYourTurn) : [...chats];
}

/** Where a chat opens: its project's Chats tab, the chat open beside the list. */
export function chatId(chat: Pick<Chat, "project" | "key">): string {
  return `${chat.project}:${chat.key}`;
}
