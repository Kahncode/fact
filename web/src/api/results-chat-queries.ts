import { queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api, type Schemas } from "@/api/client";
import { answered, retryUnrefused } from "@/api/refusal";
import { runsKey } from "@/api/runs-key";

// A chat on results (docs/spec/experiments.md, A chat on the results; `fact.api.routers.results_chats`): on a
// comparison, an experiment or a benchmark task, one open at a time on each. Read it by its subject (its open chat) or
// by its task, and take the ending its agent proposes. It starts as a new chat about its subject (`postSession`), then goes
// on as any chat on a task (`usePlanTask`). The keys start with `runs`, so whatever refetches the runs (a start, a
// session action, a run's hint) reads it again.

/** What a chat on results is about: a comparison's id, an experiment's name, a benchmark task's `bench-<n>`. */
export interface ResultsAbout {
  subject: Schemas["ResultsSubject"];
  name: string;
}

export type EndingName = Schemas["EndingName"];
/** The ending the agent proposes, as the API works it out now. */
export type EndingOffer = Schemas["EndingOffer"];
export type ResultsChat = Schemas["ResultsChat"];

/** The subject's open chat, `key` null when it has none. */
export function openResultsChatQuery(project: string, { subject, name }: ResultsAbout) {
  return queryOptions({
    queryKey: runsKey("results-chat", project, subject, name),
    queryFn: () =>
      answered(
        api.GET("/api/v1/projects/{project}/results-chat", {
          params: { path: { project }, query: { subject, name } },
        }),
      ),
  });
}

/** The chat of task `key`, open or ended. */
export function resultsChatQuery(project: string, key: string) {
  return queryOptions({
    queryKey: runsKey("results-chat", project, key),
    queryFn: () =>
      answered(
        api.GET("/api/v1/projects/{project}/results-chat", {
          params: { path: { project }, query: { key } },
        }),
      ),
    retry: retryUnrefused,
  });
}

/** Take the ending proposed: go on in the chat with a change of `.fact/`, or start the runs its button named. */
export function useTakeEnding(runId: string) {
  const client = useQueryClient();
  const params = { path: { run_id: runId } };
  return useMutation({
    mutationFn: async ({ name, changes, runs }: EndingOffer): Promise<void> => {
      if (changes)
        await answered(api.POST("/api/v1/runs/{run_id}/ending/change", { params, body: { name } }));
      else
        await answered(
          api.POST("/api/v1/runs/{run_id}/ending/start", {
            params,
            body: { name, runs: runs ?? 0 },
          }),
        );
    },
    // refused too: the number of runs may have changed since the button was read
    onSettled: () => client.invalidateQueries({ queryKey: ["runs"] }),
  });
}
