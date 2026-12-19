import { queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api } from "@/api/client";
import { refusal } from "@/api/refusal";
import type { components } from "@/api/schema";

// A person's own API tokens (docs/spec/ui-settings.md, API tokens): the list, whether a token of theirs may carry Admin
// (the API says so, the UI never infers it), and the writes: a token made (its answer is the only time it shows) and
// one revoked (Revoke, or Remove for an expired one).

export type ApiTokenCreate = components["schemas"]["ApiTokenCreate"];

export const apiTokensQuery = queryOptions({
  queryKey: ["account", "api-tokens"],
  queryFn: async () => {
    // The schema declares no error answer for this route, so look at the status, not `error`.
    const { data, response } = await api.GET("/api/v1/account/api-tokens");
    if (!response.ok || !data) throw refusal(undefined, response);
    return data;
  },
});

function useRefetchTokens() {
  const client = useQueryClient();
  return () => client.invalidateQueries(apiTokensQuery);
}

/** Make a token: the answer carries the token, this once. */
export function useCreateApiToken() {
  const refetch = useRefetchTokens();
  return useMutation({
    mutationFn: async (body: ApiTokenCreate) => {
      const { data, error, response } = await api.POST("/api/v1/account/api-tokens", { body });
      if (error) throw refusal(error, response);
      return data;
    },
    onSuccess: refetch,
  });
}

/** Revoke a token: whatever uses it is refused from then on, and it leaves the list. */
export function useRevokeApiToken() {
  const refetch = useRefetchTokens();
  return useMutation({
    mutationFn: async (tokenId: number) => {
      const { error, response } = await api.DELETE("/api/v1/account/api-tokens/{api_token_id}", {
        params: { path: { api_token_id: tokenId } },
      });
      if (!response.ok) throw refusal(error, response);
    },
    onSuccess: refetch,
  });
}
