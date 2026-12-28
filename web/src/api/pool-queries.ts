import { queryOptions, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "@/api/client";
import { projectQuery } from "@/api/queries";
import { answered, done } from "@/api/refusal";
import { RUNNER_POLL_MS } from "@/lib/refresh-times";

// A project's runner pools for Settings' Runners section and Connect a runner (docs/spec/ui-settings.md,
// Runners): the pools read, a project admin's, and its writes: a token made and named (Connect a runner), revoked (Remove,
// Cancel), the pool paused and resumed. The key starts with `projects`, so a project hint refetches it
// (`@/lib/refresh-groups`): a runner's first heartbeat sends one, and Connect a runner turns Connected. One that stops
// answering sends none, so the pools are polled too.

export function projectPoolsQuery(project: string) {
  return queryOptions({
    queryKey: ["projects", project, "pools"],
    queryFn: () =>
      answered(
        api.GET("/api/v1/pools/{project}", {
          params: { path: { project } },
        }),
        `could not load the runner pools of ${project}`,
      ),
    refetchInterval: RUNNER_POLL_MS,
  });
}

const NO_POOLS: readonly string[] = [];

/** The project's pools by key, the one its runs go to first at the top; for whoever can read the project. */
export function useProjectPools(project: string): readonly string[] {
  const { data } = useQuery({
    ...projectQuery(project),
    select: ({ pools }) => pools?.map(({ pool }) => pool),
  });
  return data ?? NO_POOLS;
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
    mutationFn: (name: string) =>
      answered(
        api.POST("/api/v1/pools/{project}/{pool}/tokens", {
          params: { path: { project, pool } },
          body: { name },
        }),
      ),
    onSuccess: refetch,
  });
}

/** Name a token, its runner's name; the token itself stays as it is. */
export function useRenamePoolToken(project: string, pool: string) {
  const refetch = useRefetchPools(project);
  return useMutation({
    mutationFn: ({ tokenId, name }: { tokenId: number; name: string }) =>
      answered(
        api.PATCH("/api/v1/pools/{project}/{pool}/tokens/{token_id}", {
          params: { path: { project, pool, token_id: tokenId } },
          body: { name },
        }),
      ),
    onSuccess: refetch,
  });
}

/** Revoke a token (Remove a runner, Cancel one waiting to connect): its runner is refused from then on. */
export function useRevokePoolToken(project: string, key: string) {
  const refetch = useRefetchPools(project);
  return useMutation({
    mutationFn: (tokenId: number) =>
      done(
        api.DELETE("/api/v1/pools/{project}/{pool}/tokens/{token_id}", {
          params: { path: { ...parts(key), token_id: tokenId } },
        }),
      ),
    onSuccess: refetch,
  });
}

/** A person's pause: no end, until a person resumes the pool. */
export function usePausePool(project: string, key: string) {
  const refetch = useRefetchPools(project);
  return useMutation({
    mutationFn: (reason: string) =>
      answered(
        api.PUT("/api/v1/pools/{project}/{pool}/pause", {
          params: { path: parts(key) },
          body: { reason },
        }),
      ),
    onSuccess: refetch,
  });
}

/** Clear the pool's pause, a runner's too. */
export function useResumePool(project: string, key: string) {
  const refetch = useRefetchPools(project);
  return useMutation({
    mutationFn: () =>
      done(
        api.DELETE("/api/v1/pools/{project}/{pool}/pause", {
          params: { path: parts(key) },
        }),
      ),
    onSuccess: refetch,
  });
}
