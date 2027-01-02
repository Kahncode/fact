import { queryOptions, useQuery, useQueryClient, type QueryClient } from "@tanstack/react-query";
import { createContext, useContext } from "react";

import { api, type Schemas } from "@/api/client";
import { answered, retryUnrefused } from "@/api/refusal";
import { runsKey } from "@/api/runs-key";

// The conversation of a chat's task, across its runs, oldest first. It is read whole once: every read after it, a change
// hint's included, asks for what came after the messages held (the route's docstring says how none is missed) and joins
// the answer to them. What is held may be from the device (`@/api/saved-chats`), or from the chat's run before this one.

type Message = Schemas["MessageOut"];

/** The opened chat (`chatId`), whose runs share one conversation; undefined where the address names no chat's task. */
export const OpenedChatContext = createContext<string | undefined>(undefined);

const CONVERSATIONS = runsKey("conversation");

export function conversationQuery(runId: string, chat: string | undefined) {
  return queryOptions({
    queryKey: [...CONVERSATIONS, runId],
    queryFn: async ({ client }) => {
      const held =
        client.getQueryData<Message[]>([...CONVERSATIONS, runId]) ??
        latestConversation(client, chat)?.messages ??
        [];
      const read = await answered(
        api.GET("/api/v1/runs/{run_id}/conversation", {
          params: { path: { run_id: runId }, query: marker(held) },
        }),
      );
      return joined(held, read);
    },
    meta: { chat },
    retry: retryUnrefused,
  });
}

/** The conversation of run `runId`'s task; until it is read for a new run of the chat, the one its last run held. */
export function useConversation(runId: string | undefined) {
  const client = useQueryClient();
  const chat = useContext(OpenedChatContext);
  return useQuery({
    ...conversationQuery(runId ?? "", chat),
    enabled: runId !== undefined,
    placeholderData: () =>
      runId === undefined ? undefined : latestConversation(client, chat)?.messages,
  });
}

/** The conversation of the chat last read, with the run it was read for. */
export function latestConversation(
  client: QueryClient,
  chat: string | undefined,
): { runId: string; messages: Message[] } | undefined {
  if (chat === undefined) return undefined;
  const [latest] = client
    .getQueryCache()
    .findAll({ queryKey: CONVERSATIONS })
    .filter((query) => query.meta?.chat === chat && query.state.data !== undefined)
    .sort((a, b) => b.state.dataUpdatedAt - a.state.dataUpdatedAt);
  return (
    latest && {
      runId: String(latest.queryKey[2]),
      messages: latest.state.data as Message[],
    }
  );
}

/** What the reader has, as the route asks for it; nothing for a first read. */
function marker(held: readonly Message[]) {
  if (held.length === 0) return {};
  return {
    after: Math.max(...held.map((message) => message.id)),
    held: held.length,
    held_deleted: held.filter((message) => message.files_deleted).length,
  };
}

/** The messages held and those read, each once, as read last, in the API's order: by time, then id. */
function joined(held: readonly Message[], read: readonly Message[]): Message[] {
  const byId = new Map([...held, ...read].map((message) => [message.id, message]));
  return [...byId.values()].sort(
    (a, b) => Date.parse(a.at) - Date.parse(b.at) || micros(a.at) - micros(b.at) || a.id - b.id,
  );
}

/** The fraction of a second of an ISO time, in microseconds: a `Date` stops at the millisecond. */
function micros(at: string): number {
  return Number((/\.(\d+)/.exec(at)?.[1] ?? "").padEnd(6, "0").slice(0, 6));
}
