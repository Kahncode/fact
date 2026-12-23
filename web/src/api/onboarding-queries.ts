import { queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api, type Schemas } from "@/api/client";
import { refusal } from "@/api/refusal";

// A project's onboarding (docs/spec/onboarding.md): whether its `.fact/project.yaml` reads yet, what its prompt is
// written from, Check again and Abandon. It sits under the project's own key: a push to its home records itself on the
// project, whose stream hint refetches it, so the page moves on without a reload; Delete project drops it with the
// project's other reads.

export type Onboarding = Schemas["Onboarding"];

export function onboardingKey(project: string) {
  return ["projects", project, "onboarding"] as const;
}

export function onboardingQuery(project: string) {
  return queryOptions({
    queryKey: onboardingKey(project),
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/projects/{project}/onboarding", {
        params: { path: { project } },
      });
      if (error) {
        throw new Error("could not load the onboarding", { cause: error });
      }
      return data;
    },
  });
}

/** Check again: read the home's `.fact/project.yaml` now, the project going live if it reads. */
export function useCheckAgain(project: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const { data, error, response } = await api.POST(
        "/api/v1/projects/{project}/onboarding/check",
        { params: { path: { project } } },
      );
      if (error) throw refusal(error, response);
      return data;
    },
    onSuccess: async (data) => {
      client.setQueryData(onboardingKey(project), data);
      if (data.status === "active") await client.invalidateQueries({ queryKey: ["projects"] });
    },
  });
}

/**
 * Abandon: delete the project as Delete project does. `onAbandoned` leaves its page first, then the lists refresh.
 * Refreshing first would refetch the deleted project while its page is still open: a 404, the page's Not found, and the
 * leaving callback lost with it.
 */
export function useAbandon(project: string, onAbandoned: () => Promise<void>) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const { error, response } = await api.DELETE("/api/v1/projects/{project}", {
        params: { path: { project } },
        body: { name: project },
      });
      if (error) throw refusal(error, response);
    },
    onSuccess: async () => {
      await onAbandoned();
      client.removeQueries({ queryKey: ["projects", project] });
      await Promise.all(
        ["projects", "runs", "notifications"].map((key) =>
          client.invalidateQueries({ queryKey: [key] }),
        ),
      );
    },
  });
}
