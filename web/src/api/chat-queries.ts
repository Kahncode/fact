import { queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api } from "@/api/client";
import { answered, done } from "@/api/refusal";

// Chats (docs/spec/ui-chats.md, Chats): a project's unsettled chats, or every project's, newest message
// first, how many are the person's turn, and marking one read as it is opened. The keys start with `runs`, so a run
// hint (a message recorded), a step hint (a turn's reply, `@/lib/refresh-groups`) and every session action read them
// again.

/** The chats of `project`, or of every project the person reads (`undefined`: Home's Chats). */
export function chatsQuery(project: string | undefined) {
  return queryOptions({
    queryKey: ["runs", "chats", project ?? null],
    queryFn: () =>
      answered(
        project
          ? api.GET("/api/v1/projects/{project}/chats", { params: { path: { project } } })
          : api.GET("/api/v1/chats"),
      ),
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
      const data = await answered(
        project
          ? api.GET("/api/v1/projects/{project}/chat-count", { params: { path: { project } } })
          : api.GET("/api/v1/chat-count"),
      );
      return data.your_turn;
    },
  });
}

/** Mark the chat of run `runId`'s task read by this person: it is no longer bold in their list. */
export function useMarkChatRead() {
  const client = useQueryClient();
  return useMutation({
    mutationFn: (runId: string) =>
      done(
        api.POST("/api/v1/runs/{run_id}/chat/read", {
          params: { path: { run_id: runId } },
        }),
      ),
    onSuccess: () => client.invalidateQueries({ queryKey: ["runs", "chats"] }),
  });
}
