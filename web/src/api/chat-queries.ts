import {
  infiniteQueryOptions,
  queryOptions,
  useMutation,
  useQueryClient,
} from "@tanstack/react-query";

import { api } from "@/api/client";
import { answered, done } from "@/api/refusal";
import { isGoingOn } from "@/lib/chat-state";
import type { AboutRef } from "@/lib/page-about";
import { RUNNER_POLL_MS, SAFETY_NET_MS } from "@/lib/refresh-times";
import { runsKey } from "@/api/runs-key";

// Chats (docs/spec/ui-chats.md, Chats): a project's unsettled chats, or every project's, newest message
// first, how many are the person's turn, and marking one read as it is opened. The keys start with `runs`, so a run
// hint (a message recorded), a step hint (a turn's reply, `@/lib/refresh-groups`) and every session action read them
// again. The chats that ended (docs/spec/chat-history.md) are read a page at a time, by the same hints.

/** The chats of `project`, or of every project the person reads (`undefined`: Home's Chats). */
export function chatsQuery(project: string | undefined) {
  return queryOptions({
    queryKey: runsKey("chats", project ?? null),
    queryFn: () =>
      answered(
        project
          ? api.GET("/api/v1/projects/{project}/chats", { params: { path: { project } } })
          : api.GET("/api/v1/chats"),
      ),
    // no hint tells that a runner went away or came back, which pauses a chat going on, and nothing else pauses one
    refetchInterval: ({ state }) =>
      state.data?.some((chat) => isGoingOn(chat.state)) ? RUNNER_POLL_MS : SAFETY_NET_MS,
  });
}

/** What a new chat about `about`, over a page, says it is about: its name, before its first message. */
export function chatAboutQuery(project: string, about: AboutRef) {
  return queryOptions({
    queryKey: ["chat-about", project, about.subject, about.ref],
    queryFn: () =>
      answered(
        api.GET("/api/v1/projects/{project}/chat-about", {
          params: { path: { project }, query: about },
        }),
      ),
    retry: false,
  });
}

/** How many chats a page of the History holds. */
const HISTORY_PAGE = 30;

/** The ended chats of `project`, or of every project, that hold every word of `q`, a page at a time. */
export function chatHistoryQuery(project: string | undefined, q: string) {
  return infiniteQueryOptions({
    queryKey: runsKey("chat-history", project ?? null, q),
    queryFn: ({ pageParam }) => {
      const query = { q, limit: HISTORY_PAGE, ...(pageParam && { after: pageParam }) };
      return answered(
        project
          ? api.GET("/api/v1/projects/{project}/chat-history", {
              params: { path: { project }, query },
            })
          : api.GET("/api/v1/chat-history", { params: { query } }),
      );
    },
    initialPageParam: "",
    getNextPageParam: (last) => (last.more ? last.chats.at(-1)?.run_id : undefined),
  });
}

/**
 * How many of those chats are the person's turn: the count of the Chats tabs, which never load the list. Its key is
 * its own, not the list's: a count shows a change sooner.
 */
export function yourTurnCountQuery(project: string | undefined) {
  return queryOptions({
    queryKey: runsKey("chat-count", project ?? null),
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
    onSuccess: () => client.invalidateQueries({ queryKey: runsKey("chats") }),
  });
}
