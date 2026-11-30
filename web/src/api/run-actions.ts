import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api } from "@/api/client";

// What a person does to a run from its page: stop it, add an instruction, answer its gate. Each refetches the run.

/** The API's own words for a refusal (`{"detail": "..."}`), such as a run no longer in Temporal. */
function refusal(error: unknown, response: Response): Error {
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  const text = typeof detail === "string" ? detail : `the API answered ${String(response.status)}`;
  return new Error(text);
}

/** The run, its live status (the instruction now queued) and the lists showing it. */
function useRefetchRun() {
  const client = useQueryClient();
  return () => client.invalidateQueries({ queryKey: ["runs"] });
}

export function useStopRun(runId: string) {
  const refetch = useRefetchRun();
  return useMutation({
    mutationFn: async ({ reason, force }: { reason: string; force: boolean }) => {
      const { data, error, response } = await api.POST("/api/v1/runs/{run_id}/stop", {
        params: { path: { run_id: runId } },
        body: { reason, force },
      });
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: refetch,
  });
}

export function useAddInstruction(runId: string) {
  const refetch = useRefetchRun();
  return useMutation({
    mutationFn: async (text: string) => {
      const { data, error, response } = await api.POST("/api/v1/runs/{run_id}/instructions", {
        params: { path: { run_id: runId } },
        body: { text },
      });
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: refetch,
  });
}

export function useAnswerGate(runId: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async ({
      gateId,
      decision,
      note,
    }: {
      gateId: string;
      decision: "approve" | "reject";
      note: string;
    }) => {
      const { data, error, response } = await api.POST("/api/v1/runs/{run_id}/gates/{gate_id}", {
        params: { path: { run_id: runId, gate_id: gateId } },
        body: { decision, note },
      });
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    // the run records the answer, which resolves the gate's inbox item and what its task needs
    onSuccess: () =>
      Promise.all(
        ["runs", "tasks", "notifications"].map((key) =>
          client.invalidateQueries({ queryKey: [key] }),
        ),
      ),
  });
}
