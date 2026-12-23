import { queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api } from "@/api/client";
import { refusal } from "@/api/refusal";

// A gate's chat (docs/spec/asking-a-person.md, Talking it through; `fact.api.routers.gate_chats`): read it, start it.
// One per gate: Chat on its card opens its page, which reads it before it has a run, and the person's first message
// starts its run. The key starts with `runs`, so whatever refetches the runs (a session action, a run's hint, the gate's
// answer) reads it again.

const RUNNING_MS = 5_000;

export function gateChatQuery(runId: string, gateId: string) {
  return queryOptions({
    queryKey: ["runs", "gate-chat", runId, gateId],
    queryFn: async () => {
      const { data, error, response } = await api.GET(
        "/api/v1/runs/{run_id}/gates/{gate_id}/chat",
        {
          params: { path: { run_id: runId, gate_id: gateId } },
        },
      );
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    // its run is the factory's, whose hints the project's stream does not carry: while it goes, read it again
    refetchInterval: (query) => (query.state.data?.running ? RUNNING_MS : false),
  });
}

/** The first message of a gate's chat (or the first after its run ended): it starts the chat's run. */
export function useStartGateChat() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async ({
      runId,
      gateId,
      message,
    }: {
      runId: string;
      gateId: string;
      message: string;
    }) => {
      const { data, error, response } = await api.POST(
        "/api/v1/runs/{run_id}/gates/{gate_id}/chat",
        {
          params: { path: { run_id: runId, gate_id: gateId } },
          body: { message, choice: null },
        },
      );
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: () => client.invalidateQueries({ queryKey: ["runs"] }),
  });
}
