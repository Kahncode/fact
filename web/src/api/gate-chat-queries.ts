import { queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api } from "@/api/client";
import { answered } from "@/api/refusal";
import type { QuestionAnswer } from "@/lib/chat-questions";

// A gate's chat (docs/spec/asking-a-person.md, Talking it through; `fact.api.routers.gate_chats`): read it, start it.
// One per gate: Chat on its card opens its page, which reads it before it has a run, and the person's first message
// starts its run. The key starts with `runs`, so whatever refetches the runs (a session action, a run's hint, the gate's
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
  });
}

/** The first message of a gate's chat (or the first after its run ended): it starts the chat's run. */
export function useStartGateChat() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({
      runId,
      gateId,
      message,
      answers = [],
    }: {
      runId: string;
      gateId: string;
      message: string;
      /** Instead of a message, the answers to what the agent asked. */
      answers?: QuestionAnswer[];
    }) =>
      answered(
        api.POST("/api/v1/runs/{run_id}/gates/{gate_id}/chat", {
          params: { path: { run_id: runId, gate_id: gateId } },
          body: { message, answers, choice: null },
        }),
      ),
    onSuccess: () => client.invalidateQueries({ queryKey: ["runs"] }),
  });
}
