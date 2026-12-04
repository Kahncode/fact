import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";

import { api } from "@/api/client";
import type { Notification } from "@/components/inbox/model";

export type Decision = "approve" | "reject";

/** The API's reason for a refusal (`{"detail": "..."}`), else a fallback. */
function reason(error: unknown, fallback: string): Error {
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  return new Error(typeof detail === "string" ? detail : fallback);
}

/** Mark it read; the API resolves one that only informs as it is read. */
async function markAsRead(id: number): Promise<Notification> {
  const params = { path: { notification_id: id } };
  const { data, error } = await api.POST("/api/v1/notifications/{notification_id}/read", {
    params,
  });
  if (error) {
    throw reason(error, "could not mark the notification read");
  }
  return data;
}

/**
 * What a person does from the inbox: read an item and answer a gate; each refetches the notifications it changed. No
 * item is dismissed by hand: it leaves the inbox once what it asks for is done.
 */
export function useInboxActions() {
  const client = useQueryClient();
  const refetch = () => client.invalidateQueries({ queryKey: ["notifications"] });

  const read = useMutation({ mutationFn: markAsRead, onSuccess: refetch });

  const answer = useMutation({
    mutationFn: async ({
      runId,
      gateId,
      decision,
      note,
    }: {
      runId: string;
      gateId: string;
      decision: Decision;
      note: string;
    }) => {
      const { error } = await api.POST("/api/v1/runs/{run_id}/gates/{gate_id}", {
        params: { path: { run_id: runId, gate_id: gateId } },
        body: { decision, note },
      });
      if (error) {
        throw reason(error, "could not answer the gate");
      }
    },
    // The API resolves the gate's notification once the run records the answer.
    onSuccess: async () => {
      await Promise.all([refetch(), client.invalidateQueries({ queryKey: ["runs"] })]);
    },
  });

  const { mutate } = read;
  const markRead = useCallback(
    (id: number, onRead?: (item: Notification) => void) => {
      mutate(id, onRead && { onSuccess: onRead });
    },
    [mutate],
  );

  return { answer, markRead };
}
