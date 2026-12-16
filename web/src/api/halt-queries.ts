import { queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api } from "@/api/client";
import { refusal } from "@/api/refusal";

// The kill switch (docs/spec/operations.md, Kill switch): the factory's halt, Halt, Release and Stop all. Admin's Kill
// switch page reads the halt from its own route; every page's banner reads it from the session, which every signed-in
// person may read, again each minute so a halt set with `curl` shows without a reload.

/** The factory's halt, as Admin's Kill switch page reads it (a factory admin's route); null while not halted. */
export const haltQuery = queryOptions({
  queryKey: ["admin", "halt"],
  queryFn: async () => {
    const { data, error, response } = await api.GET("/api/v1/admin/halt");
    if (!response.ok) throw refusal(error, response);
    return data ?? null;
  },
});

/** The factory's halt as the session carries it, for the banner on every page; null while not halted. */
export const sessionHaltQuery = queryOptions({
  queryKey: ["session", "halt"],
  queryFn: async () => {
    const { data, error, response } = await api.GET("/api/v1/auth/session");
    if (!response.ok || !data) throw refusal(error, response);
    return data.halt ?? null;
  },
  refetchInterval: 60_000,
  retry: false,
});

/** The halt's readers and the runs it may have changed. */
function useRefetchHalt() {
  const client = useQueryClient();
  return () =>
    Promise.all([
      client.invalidateQueries({ queryKey: ["admin", "halt"] }),
      client.invalidateQueries({ queryKey: ["session", "halt"] }),
      client.invalidateQueries({ queryKey: ["runs"] }),
    ]);
}

export function useHalt() {
  const client = useQueryClient();
  const refetch = useRefetchHalt();
  return useMutation({
    mutationFn: async (reason: string) => {
      const { data, error, response } = await api.PUT("/api/v1/admin/halt", { body: { reason } });
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: (halt) => {
      client.setQueryData(haltQuery.queryKey, halt);
      return refetch();
    },
  });
}

export function useReleaseHalt() {
  const client = useQueryClient();
  const refetch = useRefetchHalt();
  return useMutation({
    mutationFn: async (reason: string) => {
      const { error, response } = await api.DELETE("/api/v1/admin/halt", { body: { reason } });
      if (!response.ok) throw refusal(error, response);
    },
    onSuccess: () => {
      client.setQueryData(haltQuery.queryKey, null);
      client.setQueryData(sessionHaltQuery.queryKey, null);
      return refetch();
    },
  });
}

export function useStopAllRuns() {
  const refetch = useRefetchHalt();
  return useMutation({
    mutationFn: async (reason: string) => {
      const { data, error, response } = await api.POST("/api/v1/admin/runs/stop", {
        body: { reason },
      });
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: refetch,
  });
}
