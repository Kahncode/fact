import { queryOptions } from "@tanstack/react-query";

import { api } from "@/api/client";
import { answered } from "@/api/refusal";
import { runsKey } from "@/api/runs-key";

// A chat's choices for the composer's model picker (docs/spec/ui-chats.md, The model picker): a new chat's, its
// project's planning step's; an open or paused chat's, by its run, with the pick it runs on. `step` null: no picker.

/** A new chat's choices: every one open but one no runner pool can run, the first of them picked. */
export function newChatChoicesQuery(project: string) {
  return queryOptions({
    queryKey: ["projects", project, "chat-choices"],
    queryFn: () =>
      answered(
        api.GET("/api/v1/projects/{project}/chat-choices", {
          params: { path: { project } },
        }),
      ),
  });
}

/** An open or paused chat's choices, by its run: once it started, another harness's are for a new chat only. */
export function runChoicesQuery(runId: string) {
  return queryOptions({
    queryKey: runsKey("chat-choices", runId),
    queryFn: () =>
      answered(
        api.GET("/api/v1/runs/{run_id}/chat/choices", {
          params: { path: { run_id: runId } },
        }),
      ),
    enabled: runId !== "",
  });
}
