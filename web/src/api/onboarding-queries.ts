import { queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api } from "@/api/client";
import { refusal } from "@/api/refusal";

// A project's setup (docs/spec/onboarding.md): whether it is live yet, and Abandon. The setup itself is the project's AI
// edit (`@/api/edit-queries`).

/** Until the project is live, how often it is asked again: a push to its repository tells no page by itself. */
const ONBOARDING_MS = 10_000;

export function onboardingQuery(project: string) {
  return queryOptions({
    queryKey: ["runs", "onboarding", project],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/projects/{project}/onboarding", {
        params: { path: { project } },
      });
      if (error) {
        throw new Error("could not load the onboarding", { cause: error });
      }
      return data;
    },
    refetchInterval: (query) => (query.state.data?.status === "onboarding" ? ONBOARDING_MS : false),
  });
}

/** Abandon: stop the run if it goes, close its PR when asked, close the task and delete the project. */
/**
 * Abandon the setup: `onAbandoned` leaves its page first, then the lists refresh. Refreshing first would refetch the
 * deleted project while its page is still open: a 404, the page's Not found, and the leaving callback lost with it.
 */
export function useAbandon(project: string, onAbandoned: () => Promise<void>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (closePr: boolean) => {
      const { data, error, response } = await api.POST("/api/v1/projects/{project}/abandon", {
        params: { path: { project } },
        body: { close_pr: closePr },
      });
      if (error) throw refusal(error, response);
      return data;
    },
    onSuccess: async () => {
      await onAbandoned();
      await Promise.all(
        ["projects", "runs", "notifications"].map((key) =>
          client.invalidateQueries({ queryKey: [key] }),
        ),
      );
    },
  });
}
