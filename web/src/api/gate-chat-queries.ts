import { queryOptions } from "@tanstack/react-query";

import { api } from "@/api/client";
import { answered, retryUnrefused } from "@/api/refusal";
import { runsKey } from "@/api/runs-key";

// A gate's chat (docs/spec/asking-a-person.md, Talking it through; `fact.api.routers.gate_chats`), one per
// gate: its key, its run and what the gate asks, read before it starts too. Messages start and continue it as any chat
// on a task (`usePlanTask`). The key starts with `runs`, so whatever refetches the runs (a start, a session action, a
// run's hint, the gate's answer) reads it again.

export function gateChatQuery(runId: string, gateId: string) {
  return queryOptions({
    queryKey: runsKey("gate-chat", runId, gateId),
    queryFn: () =>
      answered(
        api.GET("/api/v1/runs/{run_id}/gates/{gate_id}/chat", {
          params: { path: { run_id: runId, gate_id: gateId } },
        }),
      ),
    retry: retryUnrefused,
  });
}
