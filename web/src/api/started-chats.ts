import { queryOptions, skipToken, useQuery, type QueryClient } from "@tanstack/react-query";

// The chat a first message just started: the run it started and what it said, kept in memory from the start's answer,
// so the chat's page shows both at once, before the task, the run or the conversation is read again. Losing it changes
// nothing but that moment.

export interface StartedChat {
  runId: string;
  message: string;
}

const startedKey = (key: string) => ["started-chat", key];

function startedChatQuery(key: string) {
  return queryOptions<StartedChat>({
    queryKey: startedKey(key),
    queryFn: skipToken, // `keepStart` writes it
  });
}

/** Keep that `message` ("": answers, whose words only the API has) started run `runId` of chat `key`. */
export function keepStart(client: QueryClient, key: string, runId: string, message = "") {
  const started: StartedChat = { runId, message };
  client.setQueryData<StartedChat>(startedKey(key), started);
}

/** The run last started here on chat `key`, if any. */
export function useStartedChat(key: string | null | undefined): StartedChat | undefined {
  return useQuery(startedChatQuery(key ?? "")).data;
}
