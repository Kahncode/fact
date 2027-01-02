import { queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type Schemas } from "@/api/client";
import { answered, retryUnrefused } from "@/api/refusal";
import { useRefetchTasks } from "@/api/task-queries";
import { runsKey } from "@/api/runs-key";

// What a chat's agent asks to be allowed (docs/spec/chat-access.md, How it asks): the open requests, those answered or
// done, and the reader's own Allow all actions. The key starts with `runs`, so its run's hint refetches it as it does the
// conversation.

type ChatRequests = Schemas["ChatRequests"];

export function chatRequestsQuery(runId: string) {
  return queryOptions({
    queryKey: runsKey("chat-requests", runId),
    queryFn: () =>
      answered(
        api.GET("/api/v1/runs/{run_id}/chat/requests", { params: { path: { run_id: runId } } }),
      ),
    retry: retryUnrefused,
  });
}

/** The requests of run `runId`'s chat; none before its first run. */
export function useChatRequests(runId: string | undefined): ChatRequests | undefined {
  return useQuery({ ...chatRequestsQuery(runId ?? ""), enabled: runId !== undefined }).data;
}

/**
 * Allow or deny a request. In a chat whose run ended it starts the next one, so what a message to it refetches is read
 * again; a refusal too, since another tab may have answered it.
 */
export function useAnswerRequest({ id, run_id }: Pick<Schemas["ChatRequestOut"], "id" | "run_id">) {
  const refetch = useRefetchTasks();
  return useMutation({
    mutationFn: (allow: boolean) =>
      answered(
        api.POST("/api/v1/runs/{run_id}/chat/requests/{request_id}", {
          params: { path: { run_id, request_id: id } },
          body: { allow },
        }),
      ),
    onSettled: refetch,
  });
}

/**
 * Turn the person's own Allow all actions on or off, in this chat alone. On, it answers the open requests it covers, so
 * it refetches what an answer does.
 */
export function useAllowAll(runId: string) {
  const client = useQueryClient();
  const refetch = useRefetchTasks();
  return useMutation({
    mutationFn: (on: boolean) =>
      answered(
        api.PUT("/api/v1/runs/{run_id}/chat/allow-all", {
          params: { path: { run_id: runId } },
          body: { on },
        }),
      ),
    onSuccess: ({ on }) => {
      const { queryKey } = chatRequestsQuery(runId);
      client.setQueryData(queryKey, (read) => read && { ...read, allow_all: on });
      return refetch();
    },
  });
}
