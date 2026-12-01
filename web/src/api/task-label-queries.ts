import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api, type Schemas } from "@/api/client";
import { refusal, useRefetchTasks, type TaskDetail } from "@/api/task-queries";

// Editing fact's labels on a task from its page (`PATCH .../tasks/{key}/labels`): ready, priority, type, complexity.

export type LabelsChange = Schemas["TaskLabelsIn"];

const READY = "fact:ready";
const PLANNED = "fact:planned";

/** The labels once `change` is written, as the API writes them: one label per prefix, `type:epic` kept. */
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
      (l) => !l.toLowerCase().startsWith(`${prefix}:`) || l.toLowerCase() === "type:epic",
    );
    next.push(`${prefix}:${value}`);
  }
  return next;
}

/** Set the task's labels; its page shows the change at once and takes it back if the API refuses it. */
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
    onError: (_error, _change, context) => {
      if (context?.before) client.setQueryData(queryKey, context.before);
    },
    onSettled: refetch,
  });
}
