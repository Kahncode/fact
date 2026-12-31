import { queryOptions, useMutation, useMutationState, useQueryClient } from "@tanstack/react-query";

import { fileIds, type SentFile } from "@/api/chat-uploads";
import { api } from "@/api/client";
import { answered, retryUnrefused } from "@/api/refusal";
import { keepStart } from "@/api/started-chats";
import type { QuestionAnswer } from "@/lib/chat-questions";

// A project's AI edit (docs/spec/ui-chats.md, AI edit; `fact.api.routers.ai_edit`): its current edit
// (none, a draft, an open PR, running) or a chat's own (ended too: its PR merged or closed), start or continue it, and discard its draft. The key starts with `runs`, so
// whatever refetches the runs (a session action, a run's hint) reads it again.

/** The project's current edit; with `key`, its edit of that task, the current one or one that ended (its PR's state). */
export function editQuery(project: string, key?: string) {
  return queryOptions({
    queryKey: key === undefined ? ["runs", "edit", project] : ["runs", "edit", project, key],
    queryFn: () =>
      answered(
        api.GET("/api/v1/projects/{project}/edit", {
          params: { path: { project }, query: key === undefined ? {} : { key } },
        }),
      ),
    retry: retryUnrefused,
  });
}

function useRefetchEdit() {
  const client = useQueryClient();
  return () => client.invalidateQueries({ queryKey: ["runs"] });
}

export interface EditMessage {
  message: string;
  /** Instead of a message, the answers to what a draft's agent asked. */
  answers?: QuestionAnswer[];
  files?: readonly SentFile[] | undefined;
}

export function postEdit(project: string, { message, answers = [], files }: EditMessage) {
  return answered(
    api.POST("/api/v1/projects/{project}/edit", {
      params: { path: { project } },
      body: { message, answers, files: fileIds(files) },
    }),
  );
}

/**
 * AI edit: start the project's edit, or continue it (a draft resumes; an open PR gets a new session on its branch). The
 * message is the first one, or the continued session's instruction.
 */
export function useStartEdit(project: string) {
  const client = useQueryClient();
  const refetch = useRefetchEdit();
  return useMutation({
    mutationKey: startEditKey(project),
    mutationFn: (sent: EditMessage) => postEdit(project, sent),
    onSuccess: ({ key, run, resumed }, { message, files }) => {
      keepStart(client, key, run.run_id, message, files, !resumed);
      return refetch();
    },
  });
}

const startEditKey = (project: string) => ["start-edit", project];

/** The message `useStartEdit` is sending, until the edit it starts is read. */
export function useSendingEdit(project: string): EditMessage | undefined {
  const sending = useMutationState({
    filters: { mutationKey: startEditKey(project), status: "pending" },
    select: (mutation) => mutation.state.variables as EditMessage,
  });
  return sending.at(-1);
}

/** Discard the project's edit draft, as planning's Discard: its run cancelled, its work branch deleted. */
export function useDiscardEdit(project: string) {
  const refetch = useRefetchEdit();
  return useMutation({
    mutationFn: () =>
      answered(
        api.POST("/api/v1/projects/{project}/edit/discard", {
          params: { path: { project } },
        }),
      ),
    onSuccess: refetch,
  });
}
