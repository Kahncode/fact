import { queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api } from "@/api/client";
import { refusal } from "@/api/refusal";

// An onboarding project's reads and actions (docs/spec/12-integrations.md, Onboarding a project): its task in the
// factory project with the task's latest run, Restart and Abandon (both the project's admins': the run is the
// factory's, but takes its access from the project it onboards). The key starts with `runs`, so a run hint refetches
// it (`@/lib/live-updates`): Restart's new run shows once started.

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
  });
}

/** Abandon: stop the run if it goes, close the onboarding PR when asked, close the task and delete the project. */
export function useAbandon(project: string) {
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
    onSuccess: () =>
      Promise.all(
        ["projects", "runs", "notifications"].map((key) =>
          client.invalidateQueries({ queryKey: [key] }),
        ),
      ),
  });
}

/** Restart: a new run of the onboarding task, with the choices New project stored on it. */
export function useRestart(project: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const { data, error, response } = await api.POST(
        "/api/v1/projects/{project}/onboarding/restart",
        {
          params: { path: { project } },
        },
      );
      if (error) throw refusal(error, response);
      return data;
    },
    onSuccess: () => client.invalidateQueries({ queryKey: ["runs"] }),
  });
}
