import type { Schemas } from "@/api/client";
import type { ChatHead } from "@/lib/chat-head";
import type { ChatState, ChatWord } from "@/lib/chat-state";

// What a Chats row says (docs/spec/ui-chats.md, Chats): each state's status dot and word, the order
// (latest message first, so a chat moves up whenever either side writes), and the filters with their counts.

export type Chat = Schemas["ChatOut"];
/** A row of the list: the open chat's follows its header, how it ended included until the list drops it. */
export type ListedChat = Chat & { ended?: ChatWord | undefined };
/** A chat that ended, a row of the History. */
export type EndedChat = Schemas["EndedChatOut"];
export type ChatOutcome = EndedChat["outcome"];
export type ChatFilter = "all" | "your_turn" | "history";

/** Each state's dot and word, in the chat's row and in its header. */
export const CHAT_STATES: Record<ChatState, ChatWord> = {
  answering: { status: "running", word: "Answering…", pulse: true },
  your_turn: { status: "waiting", word: "Your turn" },
  ready_to_commit: { status: "passed", word: "Ready to commit" },
  committing_plan: { status: "running", word: "Committing the plan…", pulse: true },
  ready_for_pr: { status: "passed", word: "Ready for PR" },
  opening_pr: { status: "running", word: "Opening the PR…", pulse: true },
  saving_draft: { status: "running", word: "Saving the draft…", pulse: true },
  paused: { status: "paused", word: "Paused" },
  in_review: { status: "waiting", word: "In review" },
  draft: { status: "queued", word: "Draft" },
};

/** How an ended chat ended, as its row says it (docs/spec/chat-history.md, The list). */
export function outcomeWord({ outcome, count }: Pick<EndedChat, "outcome" | "count">): string {
  const tasks = `${String(count ?? 0)} ${count === 1 ? "task" : "tasks"}`;
  const words: Record<ChatOutcome, string> = {
    planned: `Planned ${tasks}`,
    updated: `Updated ${tasks}`,
    committed: "Plan committed",
    answered: "Answered",
    pr_merged: "PR merged",
    pr_closed: "PR closed",
    ended: "Ended",
    runs_started: "Runs started",
    closed: "Closed",
  };
  return words[outcome];
}

/** Whether the chat led to something: its row's dot is then `passed`, else `queued`. */
export function cameToSomething(outcome: ChatOutcome): boolean {
  return outcome !== "closed" && outcome !== "pr_closed";
}

/** The tag naming a chat's workflow. */
export function workflowTag(chat: Pick<Chat, "workflow">): string {
  if (chat.workflow === "edit") return "AI edit";
  if (chat.workflow === "improve") return "improve";
  return chat.workflow === "gate" ? "gate" : "plan";
}

/** The chats, latest message first. */
export function sortChats<T extends Chat>(chats: readonly T[]): T[] {
  return [...chats].sort((a, b) => Date.parse(b.last_at) - Date.parse(a.last_at));
}

/** Whether the chat waits on the person (the Your turn filter, the tab's count). */
export function isYourTurn(chat: Pick<Chat, "state">): boolean {
  return chat.state === "your_turn";
}

export function filterChats<T extends Chat>(chats: readonly T[], filter: ChatFilter): T[] {
  return filter === "your_turn" ? chats.filter(isYourTurn) : [...chats];
}

/** The chats with the open one, `opened`, as its header says it, whatever the list last read. */
export function followHeader(
  chats: readonly Chat[],
  opened: string | undefined,
  head: ChatHead | undefined,
): ListedChat[] {
  return chats.map((chat) =>
    head?.state && chatId(chat) === opened
      ? {
          ...chat,
          state: head.state,
          paused: head.paused ?? null,
          ended: head.ended ? head.said : undefined,
        }
      : chat,
  );
}

/** Where a chat opens: its project's Chats tab, the chat open beside the list. */
export function chatId(chat: Pick<Chat, "project" | "key">): string {
  return `${chat.project}:${chat.key}`;
}
