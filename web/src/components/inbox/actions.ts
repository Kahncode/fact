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

type NotificationAction = "read" | "resolve" | "unresolve";

async function act(id: number, action: NotificationAction): Promise<Notification> {
  const params = { path: { notification_id: id } };
  const { data, error } =
    action === "read"
      ? await api.POST("/api/v1/notifications/{notification_id}/read", { params })
      : action === "resolve"
        ? await api.POST("/api/v1/notifications/{notification_id}/resolve", { params })
        : await api.POST("/api/v1/notifications/{notification_id}/unresolve", { params });
  if (error) {
    throw reason(error, `could not ${action} the notification`);
  }
  return data;
}

/** What a person does from the inbox; each refetches the notifications it changed. */
export function useInboxActions() {
  const client = useQueryClient();
  const refetch = () => client.invalidateQueries({ queryKey: ["notifications"] });

  const mark = useMutation({
    mutationFn: ({ id, action }: { id: number; action: NotificationAction }) => act(id, action),
    onSuccess: refetch,
  });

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

  const { mutate } = mark;
  const markRead = useCallback(
    (id: number) => {
      mutate({ id, action: "read" });
    },
    [mutate],
  );

  return { mark, answer, markRead };
}
