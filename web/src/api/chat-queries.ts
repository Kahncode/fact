import { queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api } from "@/api/client";
import { refusal } from "@/api/refusal";

// Chats (docs/spec/ui-chats.md, Chats): a project's unsettled chats, or every project's, newest message
// first, how many are the person's turn, and marking one read as it is opened. The keys start with `runs`, so a run
// hint (a message recorded), a step hint (a turn's reply, `@/lib/refresh-groups`) and every session action read them
// again.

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
  });
}

/**
 * How many of those chats are the person's turn: the count of the Chats tabs, which never load the list. Its key is
 * its own, not the list's: a count shows a change sooner.
 */
export function yourTurnCountQuery(project: string | undefined) {
  return queryOptions({
    queryKey: ["runs", "chat-count", project ?? null],
    queryFn: async () => {
      const { data, error, response } = project
        ? await api.GET("/api/v1/projects/{project}/chat-count", { params: { path: { project } } })
        : await api.GET("/api/v1/chat-count");
      if (!response.ok || !data) throw refusal(error, response);
      return data.your_turn;
    },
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
