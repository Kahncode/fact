import { queryOptions, skipToken, useQuery, type QueryClient } from "@tanstack/react-query";

import type { SentFile } from "@/api/chat-uploads";
import type { Schemas } from "@/api/client";

// The chat a first message just started: the run it started and what it said, kept in memory from the start's answer,
// so the chat's page shows both at once, before the task, the run or the conversation is read again. Losing it changes
// nothing but that moment.

export interface StartedChat {
  runId: string;
  message: string;
  files: readonly SentFile[];
  /**
   * The message is the new task's body, which opens its conversation: none of the messages the conversation records,
   * unless it has files, which only a recorded message holds.
   */
  isTaskBody: boolean;
  /** What the chat was opened on, over a page. */
  about?: Schemas["ChatAbout"] | undefined;
}

const startedKey = (key: string) => ["started-chat", key];

function startedChatQuery(key: string) {
  return queryOptions<StartedChat>({
    queryKey: startedKey(key),
    queryFn: skipToken, // `keepStart` writes it
  });
}

/** Keep that `message` ("": answers, whose words only the API has) and its `files` started run `runId` of chat `key`. */
export function keepStart(
  client: QueryClient,
  key: string,
  runId: string,
  message = "",
  files: readonly SentFile[] = [],
  isTaskBody = false,
  about?: Schemas["ChatAbout"],
) {
  const started: StartedChat = { runId, message, files, isTaskBody, about };
  client.setQueryData<StartedChat>(startedKey(key), started);
}

/** The run last started here on chat `key`, if any. */
export function useStartedChat(key: string | null | undefined): StartedChat | undefined {
  return useQuery(startedChatQuery(key ?? "")).data;
}

/** Whether what the person sent is known here, a text or files: the chat's page can show it before it is read. */
export function isSaid(started: StartedChat | undefined): started is StartedChat {
  return started !== undefined && (started.message !== "" || started.files.length > 0);
}

/**
 * A just-started chat's title until it is read: its first message's first line, or its files' names with no text, as the
 * API titles a session task.
 */
export function startedTitle({ message, files }: StartedChat): string {
  const text = message.trim();
  if (!text) return files.map((file) => file.name).join(", ");
  return text.split("\n", 1)[0]?.trim() ?? "";
}
