import { queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api } from "@/api/client";
import { refusal } from "@/api/refusal";
import { RUNNER_POLL_MS } from "@/lib/refresh-times";

// A project's runner pools for Settings' Runners section and Connect a runner (docs/spec/ui-settings.md,
// Runners): the pools read, a project admin's, and its writes: a token made and named (Connect a runner), revoked (Remove,
// Cancel), the pool paused and resumed. The key starts with `projects`, so a project hint refetches it
// (`@/lib/refresh-groups`): a runner's first heartbeat sends one, and Connect a runner turns Connected. One that stops
// answering sends none, so the pools are polled too.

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
    refetchInterval: RUNNER_POLL_MS,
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
      const { data, error, response } = await api.POST("/api/v1/pools/{project}/{pool}/tokens", {
        params: { path: { project, pool } },
        body: { name },
      });
      if (error) throw refusal(error, response);
      return data;
    },
    onSuccess: refetch,
  });
}

/** Name a token, its runner's name; the token itself stays as it is. */
export function useRenamePoolToken(project: string, pool: string) {
  const refetch = useRefetchPools(project);
  return useMutation({
    mutationFn: async ({ tokenId, name }: { tokenId: number; name: string }) => {
      const { data, error, response } = await api.PATCH(
        "/api/v1/pools/{project}/{pool}/tokens/{token_id}",
        { params: { path: { project, pool, token_id: tokenId } }, body: { name } },
      );
      if (error) throw refusal(error, response);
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
      if (!response.ok) throw refusal(error, response);
    },
    onSuccess: refetch,
  });
}

/** A person's pause: no end, until a person resumes the pool. */
export function usePausePool(project: string, key: string) {
  const refetch = useRefetchPools(project);
  return useMutation({
    mutationFn: async (reason: string) => {
      const { data, error, response } = await api.PUT("/api/v1/pools/{project}/{pool}/pause", {
        params: { path: parts(key) },
        body: { reason },
      });
      if (error) throw refusal(error, response);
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
      if (!response.ok) throw refusal(error, response);
    },
    onSuccess: refetch,
  });
}
