import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api, type Schemas } from "@/api/client";
import { refusal } from "@/api/refusal";
import { useRefetchTasks, type TaskDetail } from "@/api/task-queries";

// Editing fact's labels on a task from its page (`PATCH .../tasks/{key}/labels`): ready, priority, type, complexity;
// and syncing a task from its tracker now (`POST .../tasks/{key}/sync`).

export type LabelsChange = Schemas["TaskLabelsIn"];

const READY = "fact:ready";
const PLANNED = "fact:planned";
const KEPT_TYPES = new Set(["type:epic", "type:human"]); // not work types: the Type field leaves them

/** The labels once `change` is written, as the API writes them: one label per prefix, `type:epic` and `type:human` kept. */
export function changedLabels(labels: readonly string[], change: LabelsChange): string[] {
  let next = [...labels];
  if (change.ready != null) {
    const [on, off] = change.ready ? [READY, PLANNED] : [PLANNED, READY];
    next = next.filter((label) => label.toLowerCase() !== off);
    if (!next.some((label) => label.toLowerCase() === on)) next.push(on);
  }
  for (const prefix of ["priority", "type", "complexity"] as const) {
    const value = change[prefix];
    if (value == null) continue;
    next = next.filter(
      (l) => !l.toLowerCase().startsWith(`${prefix}:`) || KEPT_TYPES.has(l.toLowerCase()),
    );
    next.push(`${prefix}:${value}`);
  }
  return next;
}

/**
 * Set the task's labels; its page shows the change at once and takes it back if the API refuses it. What the save
 * returned replaces what a read started before it brought meanwhile, and such a read still under way is dropped.
 */
export function useSetTaskLabels(project: string, key: string) {
  const client = useQueryClient();
  const refetch = useRefetchTasks();
  const queryKey = ["tasks", project, "one", key];
  return useMutation({
    mutationFn: async (change: LabelsChange) => {
      const { data, error, response } = await api.PATCH(
        "/api/v1/projects/{project}/tasks/{key}/labels",
        { params: { path: { project, key } }, body: change },
      );
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onMutate: async (change) => {
      await client.cancelQueries({ queryKey });
      const before = client.getQueryData<TaskDetail>(queryKey);
      if (before) {
        client.setQueryData<TaskDetail>(queryKey, {
          ...before,
          labels: changedLabels(before.labels, change),
          priority: change.priority ?? before.priority,
          type: change.type ?? before.type,
          complexity: change.complexity ?? before.complexity,
        });
      }
      return { before };
    },
    onSuccess: async ({ labels, priority, type, complexity }) => {
      await client.cancelQueries({ queryKey });
      client.setQueryData<TaskDetail>(
        queryKey,
        (task) => task && { ...task, labels, priority, type, complexity },
      );
    },
    onError: (_error, _change, context) => {
      if (context?.before) client.setQueryData(queryKey, context.before);
    },
    onSettled: refetch,
  });
}

/**
 * Sync an issue from GitHub now (`POST .../tasks/{key}/sync`), from the search box (which opens the task's page at
 * once): the task lists, the page and the search read again once the mirror has it.
 */
export function useSyncTask() {
  const client = useQueryClient();
  const refetch = useRefetchTasks();
  const sync = useMutation({
    mutationFn: async ({ project, key }: { project: string; key: string }) => {
      const { data, error, response } = await api.POST(
        "/api/v1/projects/{project}/tasks/{key}/sync",
        { params: { path: { project, key } } },
      );
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: () => Promise.all([refetch(), client.invalidateQueries({ queryKey: ["search"] })]),
  });
  return (project: string, key: string) => {
    sync.mutate({ project, key });
  };
}
