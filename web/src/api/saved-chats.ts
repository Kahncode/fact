import { hashKey, type Query, type QueryClient, type QueryKey } from "@tanstack/react-query";

import { conversationQuery, latestConversation } from "@/api/conversation-queries";
import { editQuery } from "@/api/edit-queries";
import { gateChatQuery } from "@/api/gate-chat-queries";
import { Refusal } from "@/api/refusal";
import { resultsChatQuery } from "@/api/results-chat-queries";
import { runQuery } from "@/api/run-queries";
import { taskQuery } from "@/api/task-queries";
import { gateOfChatKey, isEditKey } from "@/lib/chats";
import { dropChat, loadChat, saveChat, type SavedAnswer } from "@/lib/chat-store";
import { resultsOfChatKey } from "@/lib/results-chat";

// An opened chat and the device (docs/spec/ui-chats.md, Opening a chat again): the API's answers its page is drawn from
// are put back in the app's cache as they were saved, stale, so the page draws them and reads what is new, and each new
// answer saves them again. The session's live state is not saved: what may be sent or committed is only ever offered
// from a fresh read.

export interface OpenedChat {
  /** `chatId`. */
  id: string;
  project: string;
  key: string;
}

/** What the chat's page reads to know its run, the one it cannot draw without first. */
function pageKeys(client: QueryClient, { project, key }: OpenedChat): [QueryKey, ...QueryKey[]] {
  if (isEditKey(key)) return [editQuery(project, key).queryKey, taskQuery(project, key).queryKey];
  if (resultsOfChatKey(key)) return [resultsChatQuery(project, key).queryKey];
  const gate = gateOfChatKey(key);
  if (!gate) return [taskQuery(project, key).queryKey];
  const { queryKey } = gateChatQuery(gate.runId, gate.gateId);
  const about = client.getQueryData(queryKey);
  return about ? [queryKey, taskQuery(about.gate_project, about.task_key).queryKey] : [queryKey];
}

/** The answers the chat's page is drawn from, once the cache holds its conversation. */
function answersOf(client: QueryClient, chat: OpenedChat): SavedAnswer[] | undefined {
  const page = pageKeys(client, chat);
  const conversation = latestConversation(client, chat.id);
  if (!conversation || client.getQueryData(page[0]) === undefined) return undefined;
  const { runId } = conversation;
  return [...page, runQuery(runId).queryKey, conversationQuery(runId, chat.id).queryKey].flatMap(
    (queryKey) => {
      const state = client.getQueryState(queryKey);
      return state?.data === undefined
        ? []
        : [{ queryKey, data: state.data, updatedAt: state.dataUpdatedAt }];
    },
  );
}

/** Put what the device saved of the chat in the cache, where it holds nothing. */
export async function restoreChat(client: QueryClient, { id }: OpenedChat): Promise<void> {
  const saved = await loadChat(id);
  for (const { queryKey, data, updatedAt } of saved?.answers ?? []) {
    if (client.getQueryData(queryKey) !== undefined) continue;
    client
      .getQueryCache()
      // `meta`: the conversation is this chat's, whichever of its runs the page asks for
      .build(client, client.defaultQueryOptions({ queryKey, meta: { chat: id } }))
      .setData(data, { updatedAt, manual: true });
  }
}

/** Whether the query is one the chat's page is drawn from. */
function isOf(client: QueryClient, chat: OpenedChat, query: Query): boolean {
  const [root, second, runId] = query.queryKey;
  if (root === "runs" && second === "conversation") return query.meta?.chat === chat.id;
  if (root === "runs" && second === "detail")
    return latestConversation(client, chat.id)?.runId === runId;
  return pageKeys(client, chat).some((key) => hashKey(key) === query.queryHash);
}

/** Whether the API does not let the person read it: not theirs any more, or gone. */
function isUnreadable(error: unknown): boolean {
  return error instanceof Refusal && (error.status === 403 || error.status === 404);
}

/**
 * Save the opened chat at each new answer, until the returned function is called. Once the API refuses one, the chat is
 * deleted from the device and the answer from the cache, so the page shows the refusal and not what it was drawn from.
 */
export function followChat(client: QueryClient, chat: OpenedChat): () => void {
  const openedAt = Date.now();
  const save = () => {
    const answers = answersOf(client, chat);
    if (answers) void saveChat({ id: chat.id, openedAt, answers });
  };
  save(); // read before it was followed: opened again from the cache
  return client.getQueryCache().subscribe((event) => {
    if (event.type !== "updated") return;
    const { action } = event;
    const query = event.query as Query;
    if (action.type === "success" && !action.manual) {
      if (isOf(client, chat, query)) save();
    } else if (action.type === "error" && isUnreadable(action.error) && isOf(client, chat, query)) {
      void dropChat(chat.id);
      query.setState({ data: undefined, dataUpdatedAt: 0 });
    }
  });
}
