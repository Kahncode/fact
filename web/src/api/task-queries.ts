import { queryOptions, useMutation, useQueryClient } from "@tanstack/react-query";

import { api, type Schemas } from "@/api/client";
import type { TasksSearch } from "@/lib/tasks-search";

// The Tasks page's reads and actions. The keys start with `tasks`, so a run hint on the stream refetches them (a run
// starting or ending changes a task's state and last run).

export type Task = Schemas["TaskOut"];

/** The project's open tasks, as its tracker has them now, narrowed by the filters. */
export function tasksQuery(project: string, filters: TasksSearch = {}) {
  const query = Object.fromEntries(
    Object.entries(filters).filter(([, value]) => value !== undefined),
  );
  return queryOptions({
    queryKey: ["tasks", project, "list", filters],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/projects/{project}/tasks", {
        params: { path: { project }, query },
      });
      if (error) {
        throw new Error(`could not load the tasks of ${project}`, { cause: error });
      }
      return data;
    },
  });
}

/** One task with its body, acceptance criteria, relations and runs. */
export function taskQuery(project: string, key: string) {
  return queryOptions({
    queryKey: ["tasks", project, "one", key],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/projects/{project}/tasks/{key}", {
        params: { path: { project, key } },
      });
      if (error) {
        throw new Error(`could not load task ${key}`, { cause: error });
      }
      return data;
    },
  });
}

/** The API's words for a refusal: its `detail`, a message or `{message, ...}` (unfinished dependencies). */
function refusal(error: unknown, response: Response): Error {
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  if (typeof detail === "string") return new Error(detail);
  const message = (detail as { message?: unknown } | undefined)?.message;
  if (typeof message === "string") return new Error(message);
  return new Error(`the API answered ${String(response.status)}`);
}

function useRefetchTasks() {
  const client = useQueryClient();
  return () =>
    Promise.all([
      client.invalidateQueries({ queryKey: ["tasks"] }),
      client.invalidateQueries({ queryKey: ["runs"] }),
    ]);
}

/** Start the project's workflow for the task, as a person (`POST /runs/start`). */
async function startRun(project: string, taskKey: string) {
  const { data, error, response } = await api.POST("/api/v1/runs/start", {
    body: { task_key: taskKey, project, override_deps: false, scheduled: false },
  });
  if (!response.ok || !data) throw refusal(error, response);
  return data;
}

/** Run now on one project's task. */
export function useStartRun(project: string) {
  const refetch = useRefetchTasks();
  return useMutation({
    mutationFn: (taskKey: string) => startRun(project, taskKey),
    onSuccess: refetch,
  });
}

/** Run now on any project's task: the search box's "Start a run" action. */
export function useStartAnyRun() {
  const refetch = useRefetchTasks();
  return useMutation({
    mutationFn: ({ project, taskKey }: { project: string; taskKey: string }) =>
      startRun(project, taskKey),
    onSuccess: refetch,
  });
}

/** Mark ready: add `fact:ready` to the issue (dropping `fact:planned`). */
export function useMarkReady(project: string) {
  const refetch = useRefetchTasks();
  return useMutation({
    mutationFn: async (key: string) => {
      const { data, error, response } = await api.POST(
        "/api/v1/projects/{project}/tasks/{key}/ready",
        { params: { path: { project, key } } },
      );
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: refetch,
  });
}

const READY_LABEL = "fact:ready";

function marked(task: Pick<Task, "labels">): boolean {
  return task.labels.some((label) => label.toLowerCase() === READY_LABEL);
}

/**
 * Whether Run now may start the task: marked ready with nothing blocking it (no ancestor not ready, every
 * dependency done) and no run going. A task held for a person qualifies too: starting it by hand releases the hold.
 */
export function canRunNow(task: Pick<Task, "state" | "labels" | "blocked_by">): boolean {
  const open = task.state === "ready" || task.state === "needs_human";
  return open && marked(task) && task.blocked_by.length === 0;
}

/** Whether Mark ready has something to do: an open task not yet marked ready. */
export function canMarkReady(task: Pick<Task, "state" | "labels">): boolean {
  return task.state !== "closed" && !marked(task);
}
