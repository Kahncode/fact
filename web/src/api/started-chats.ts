import { queryOptions, skipToken, useQuery, type QueryClient } from "@tanstack/react-query";

// The chat a first message just started: the run it started and what it said, kept in memory from the start's answer,
// so the chat's page shows both at once, before the task, the run or the conversation is read again. Losing it changes
// nothing but that moment.

export interface StartedChat {
  runId: string;
  message: string;
  /** The message is the new task's body, which opens its conversation: none of the messages the conversation records. */
  isTaskBody: boolean;
}

const startedKey = (key: string) => ["started-chat", key];

function startedChatQuery(key: string) {
  return queryOptions<StartedChat>({
    queryKey: startedKey(key),
    queryFn: skipToken, // `keepStart` writes it
  });
}

/** Keep that `message` ("": answers, whose words only the API has) started run `runId` of chat `key`. */
export function keepStart(
  client: QueryClient,
  key: string,
  runId: string,
  message = "",
  isTaskBody = false,
) {
  const started: StartedChat = { runId, message, isTaskBody };
  client.setQueryData<StartedChat>(startedKey(key), started);
}

/** The run last started here on chat `key`, if any. */
export function useStartedChat(key: string | null | undefined): StartedChat | undefined {
  return useQuery(startedChatQuery(key ?? "")).data;
}

/** A just-started chat's title until it is read: its first message's first line, as the API titles a session task. */
export function startedTitle(message: string): string {
  return message.trim().split("\n", 1)[0]?.trim() ?? "";
}
