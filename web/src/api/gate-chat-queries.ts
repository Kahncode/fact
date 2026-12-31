import { queryOptions, useMutation, useQueryClient, type QueryClient } from "@tanstack/react-query";

import { fileIds, type SentFile } from "@/api/chat-uploads";
import { api, type Schemas } from "@/api/client";
import { answered, retryUnrefused } from "@/api/refusal";
import { keepStart } from "@/api/started-chats";
import type { QuestionAnswer } from "@/lib/chat-questions";

// A gate's chat (docs/spec/asking-a-person.md, Talking it through; `fact.api.routers.gate_chats`): read it, start it.
// One per gate: the person's first message, the one Chat on its card sends with the click or their own, starts its run;
// its page opened by link reads it before. The key starts with `runs`, so whatever refetches the runs (a session action, a run's hint, the gate's
// answer) reads it again.

export function gateChatQuery(runId: string, gateId: string) {
  return queryOptions({
    queryKey: ["runs", "gate-chat", runId, gateId],
    queryFn: () =>
      answered(
        api.GET("/api/v1/runs/{run_id}/gates/{gate_id}/chat", {
          params: { path: { run_id: runId, gate_id: gateId } },
        }),
      ),
    retry: retryUnrefused,
  });
}

export interface GateMessage {
  runId: string;
  gateId: string;
  message: string;
  /** Instead of a message, the answers to what the agent asked. */
  answers?: QuestionAnswer[];
  files?: readonly SentFile[] | undefined;
}

export function postGateChat({ runId, gateId, message, answers = [], files }: GateMessage) {
  return answered(
    api.POST("/api/v1/runs/{run_id}/gates/{gate_id}/chat", {
      params: { path: { run_id: runId, gate_id: gateId } },
      body: { message, answers, choice: null, files: fileIds(files) },
    }),
  );
}

/** Show the gate's chat as its start answered it, before it is read again. */
export function keepGateChat(
  client: QueryClient,
  chat: Schemas["GateChat"],
  message: string,
  files?: readonly SentFile[],
) {
  if (chat.run_id) keepStart(client, chat.key, chat.run_id, message, files);
  client.setQueryData(gateChatQuery(chat.gate_run_id, chat.gate_id).queryKey, chat);
}

/** The first message of a gate's chat (or the first after its run ended): it starts the chat's run. */
export function useStartGateChat() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: postGateChat,
    onSuccess: (chat, { message, files }) => {
      keepGateChat(client, chat, message, files);
      return client.invalidateQueries({ queryKey: ["runs"] });
    },
  });
}
