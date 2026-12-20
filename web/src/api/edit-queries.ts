import { queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api } from "@/api/client";
import { refusal } from "@/api/refusal";

// A project's AI edit (docs/spec/ui-chats.md, AI edit; `fact.api.routers.ai_edit`): its current edit
// (none, a draft, an open PR, running) or a chat's own (ended too: its PR merged or closed), start or continue it, and discard its draft. The key starts with `runs`, so
// whatever refetches the runs (a session action, a run's hint) reads it again.

const RUNNING_MS = 5_000;

/** The project's current edit; with `key`, its edit of that task, the current one or one that ended (its PR's state). */
export function editQuery(project: string, key?: string) {
  return queryOptions({
    queryKey: key === undefined ? ["runs", "edit", project] : ["runs", "edit", project, key],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/api/v1/projects/{project}/edit", {
        params: { path: { project }, query: key === undefined ? {} : { key } },
      });
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    // its run is the factory's, whose hints the project's stream does not carry: while it goes, read it again
    refetchInterval: (query) => (query.state.data?.state === "running" ? RUNNING_MS : false),
  });
}

function useRefetchEdit() {
  const client = useQueryClient();
  return () => client.invalidateQueries({ queryKey: ["runs"] });
}

/**
 * AI edit: start the project's edit, or continue it (a draft resumes; an open PR gets a new session on its branch). The
 * message is the first one (empty: the agent speaks first), or the continued session's instruction.
 */
export function useStartEdit(project: string) {
  const refetch = useRefetchEdit();
  return useMutation({
    mutationFn: async (message: string) => {
      const { data, error, response } = await api.POST("/api/v1/projects/{project}/edit", {
        params: { path: { project } },
        body: { message },
      });
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: refetch,
  });
}

/** Discard the project's edit draft, as planning's Discard: its run cancelled, its work branch deleted. */
export function useDiscardEdit(project: string) {
  const refetch = useRefetchEdit();
  return useMutation({
    mutationFn: async () => {
      const { data, error, response } = await api.POST("/api/v1/projects/{project}/edit/discard", {
        params: { path: { project } },
      });
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: refetch,
  });
}
