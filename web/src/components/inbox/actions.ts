import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useCallback } from "react";

import { api } from "@/api/client";
import { answered, done } from "@/api/refusal";
import type { Notification } from "@/components/inbox/model";

export type Decision = "approve" | "reject";

/** Mark it read; the API resolves one that only informs as it is read. */
async function markAsRead(id: number): Promise<Notification> {
  const params = { path: { notification_id: id } };
  return answered(
    api.POST("/api/v1/notifications/{notification_id}/read", {
      params,
    }),
  );
}

/**
 * What a person does from the inbox: read an item and answer a gate; each refetches the notifications it changed. No
 * item is dismissed by hand: it leaves the inbox once what it asks for is done.
 */
export function useInboxActions() {
  const client = useQueryClient();
  const refetch = () => client.invalidateQueries({ queryKey: ["notifications"] });

  const read = useMutation({
    mutationFn: ({ id }: { id: number; onRead?: ((item: Notification) => void) | undefined }) =>
      markAsRead(id),
    // Told before the refetch, which takes a resolved item out of the list: what keeps it open must know by then. A
    // callback given to `mutate` would run only once every notifications query was read again.
    onSuccess: (item, { onRead }) => {
      onRead?.(item);
      return refetch();
    },
  });

  const answer = useMutation({
    mutationFn: ({
      runId,
      gateId,
      decision,
      note,
    }: {
      runId: string;
      gateId: string;
      decision: Decision;
      note: string;
    }) =>
      done(
        api.POST("/api/v1/runs/{run_id}/gates/{gate_id}", {
          params: { path: { run_id: runId, gate_id: gateId } },
          body: { decision, note },
        }),
      ),
    // The API resolves the gate's notification once the run records the answer.
    onSuccess: async () => {
      await Promise.all([refetch(), client.invalidateQueries({ queryKey: ["runs"] })]);
    },
  });

  const { mutate } = read;
  const markRead = useCallback(
    (id: number, onRead?: (item: Notification) => void) => {
      mutate({ id, onRead });
    },
    [mutate],
  );

  return { answer, markRead };
}
