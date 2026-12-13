import { queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api } from "@/api/client";
import { refusal } from "@/api/refusal";

// Chats (docs/spec/11-ui-and-notifications.md, Chats): a project's unsettled chats, or every project's, newest message
// first, and marking one read as it is opened. The list's key starts with `runs`, so a
// run hint, a step hint (a turn's reply, `@/lib/live-updates`) and every session action read it again.

const POLL_MS = 15_000; // what no hint tells: a message recorded between a turn's steps

/** The chats of `project`, or of every project the person reads (`undefined`: Home's Chats). */
export function chatsQuery(project: string | undefined) {
  return queryOptions({
    queryKey: ["runs", "chats", project ?? null],
    queryFn: async () => {
      const { data, error, response } = project
        ? await api.GET("/api/v1/projects/{project}/chats", { params: { path: { project } } })
        : await api.GET("/api/v1/chats");
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    refetchInterval: POLL_MS,
  });
}

/** Mark the chat of run `runId`'s task read by this person: it is no longer bold in their list. */
export function useMarkChatRead() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (runId: string) => {
      const { error, response } = await api.POST("/api/v1/runs/{run_id}/chat/read", {
        params: { path: { run_id: runId } },
      });
      if (!response.ok) throw refusal(error, response);
    },
    onSuccess: () => client.invalidateQueries({ queryKey: ["runs", "chats"] }),
  });
}
