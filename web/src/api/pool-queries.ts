import { queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api } from "@/api/client";
import { detailOf } from "@/lib/api-errors";

// A project's runner pools for Settings' Runners section and Connect a runner (docs/spec/11-ui-and-notifications.md,
// Runners): the pools read, a project admin's, and its writes: a token made (Connect a runner), revoked (Remove,
// Cancel), the pool paused and resumed. The key starts with `projects`, so a project hint refetches it
// (`@/lib/live-updates`): a runner's first heartbeat sends one, and Connect a runner turns Connected.

export function projectPoolsQuery(project: string) {
  return queryOptions({
    queryKey: ["projects", project, "pools"],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/pools/{project}", {
        params: { path: { project } },
      });
      if (error) throw new Error(`could not load the runner pools of ${project}`, { cause: error });
      return data;
    },
  });
}

/** `acme/default` as the path's two parts. */
function parts(key: string): { project: string; pool: string } {
  const at = key.indexOf("/");
  return { project: key.slice(0, at), pool: key.slice(at + 1) };
}

function useRefetchPools(project: string) {
  const client = useQueryClient();
  return () => client.invalidateQueries(projectPoolsQuery(project));
}

/** Make a pool token named `name`: the answer is the only time the token shows. */
export function useCreatePoolToken(project: string, pool: string) {
  const refetch = useRefetchPools(project);
  return useMutation({
    mutationFn: async (name: string) => {
      const { data, error } = await api.POST("/api/v1/pools/{project}/{pool}/tokens", {
        params: { path: { project, pool } },
        body: { name },
      });
      if (error) throw new Error(detailOf(error, "the API refused"));
      return data;
    },
    onSuccess: refetch,
  });
}

/** Revoke a token (Remove a runner, Cancel one waiting to connect): its runner is refused from then on. */
export function useRevokePoolToken(project: string, key: string) {
  const refetch = useRefetchPools(project);
  return useMutation({
    mutationFn: async (tokenId: number) => {
      const { error, response } = await api.DELETE(
        "/api/v1/pools/{project}/{pool}/tokens/{token_id}",
        { params: { path: { ...parts(key), token_id: tokenId } } },
      );
      if (!response.ok) throw new Error(detailOf(error, "the API refused"));
    },
    onSuccess: refetch,
  });
}

/** A person's pause: no end, until a person resumes the pool. */
export function usePausePool(project: string, key: string) {
  const refetch = useRefetchPools(project);
  return useMutation({
    mutationFn: async (reason: string) => {
      const { data, error } = await api.PUT("/api/v1/pools/{project}/{pool}/pause", {
        params: { path: parts(key) },
        body: { reason },
      });
      if (error) throw new Error(detailOf(error, "the API refused"));
      return data;
    },
    onSuccess: refetch,
  });
}

/** Clear the pool's pause, a runner's too. */
export function useResumePool(project: string, key: string) {
  const refetch = useRefetchPools(project);
  return useMutation({
    mutationFn: async () => {
      const { error, response } = await api.DELETE("/api/v1/pools/{project}/{pool}/pause", {
        params: { path: parts(key) },
      });
      if (!response.ok) throw new Error(detailOf(error, "the API refused"));
    },
    onSuccess: refetch,
  });
}
