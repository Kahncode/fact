import { queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api } from "@/api/client";
import { refusal } from "@/api/refusal";
import { API_POLL_MS } from "@/lib/refresh-times";

// The kill switch (docs/spec/operations.md, Kill switch): the factory's halt, Halt, Release and Stop all. Admin's
// Danger zone reads the halt from its own route; every page's banner reads it from the session, which every signed-in
// person may read, again each minute so a halt set with `curl` shows without a reload.

/** The factory's halt, as Admin's Danger zone reads it (a factory admin's route); null while not halted. */
export const haltQuery = queryOptions({
  queryKey: ["admin", "halt"],
  queryFn: async () => {
    const { data, error, response } = await api.GET("/api/v1/admin/halt");
    if (!response.ok) throw refusal(error, response);
    return data ?? null;
  },
});

/** What the session says holds the whole factory, for the banners of every page: one read for the two of them. */
const sessionHoldsQuery = queryOptions({
  queryKey: ["session", "holds"],
  queryFn: async () => {
    const { data, error, response } = await api.GET("/api/v1/auth/session");
    if (!response.ok || !data) throw refusal(error, response);
    return { halt: data.halt ?? null, upgrade: data.upgrade ?? null };
  },
  refetchInterval: API_POLL_MS,
  retry: false,
});

/** The factory's halt as the session carries it; null while not halted. */
export const sessionHaltQuery = queryOptions({
  ...sessionHoldsQuery,
  select: ({ halt }) => halt,
});

/**
 * A breaking upgrade holding the factory, as the session carries it (docs/spec/upgrades.md, On the hosted factory),
 * read again each minute so its banner goes once the upgrade ends; null while none holds it.
 */
export const sessionUpgradeQuery = queryOptions({
  ...sessionHoldsQuery,
  select: ({ upgrade }) => upgrade,
});

/** The halt's readers and the runs it may have changed. */
function useRefetchHalt() {
  const client = useQueryClient();
  return () =>
    Promise.all([
      client.invalidateQueries({ queryKey: ["admin", "halt"] }),
      client.invalidateQueries({ queryKey: sessionHoldsQuery.queryKey }),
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
      client.setQueryData(sessionHoldsQuery.queryKey, (held) => held && { ...held, halt: null });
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
