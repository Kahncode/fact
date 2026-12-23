import {
  queryOptions,
  useMutation,
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";

import { api, type Schemas } from "@/api/client";
import { refusal } from "@/api/refusal";
import { isInternalKey, isSessionTaskKey } from "@/lib/task-key";
import { isScheduleOff, taskStatus } from "@/lib/task-status";
import { trackerSearch, type TasksSearch } from "@/lib/tasks-search";

// The Tasks page's reads and actions. The keys start with `tasks`, so a run hint on the stream refetches them (a run
// starting or ending changes a task's state and last run).

export type Task = Schemas["TaskOut"];
export type TaskDetail = Schemas["TaskDetail"];
/** Which of the mirror's tasks a list holds: the open ones (the queue), or the closed ones too (All tasks). */
export type TaskScope = "open" | "all";

/** The project's tasks from fact's copy of them (the task mirror), each with its place in the queue. */
export function tasksQuery(project: string, scope: TaskScope = "open") {
  return queryOptions({
    queryKey: scope === "open" ? ["tasks", project, "list"] : ["tasks", project, "list", scope],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/projects/{project}/tasks", {
        params: { path: { project }, query: scope === "open" ? {} : { scope } },
      });
      if (error) {
        throw new Error(`could not load the tasks of ${project}`, { cause: error });
      }
      return data;
    },
  });
}

/** The project's task tracker: its list of tasks and its own search for the page's text and filters. */
export function trackerQuery(project: string, search: TasksSearch) {
  const query = Object.fromEntries(
    Object.entries(trackerSearch(search)).filter(([, value]) => value !== undefined),
  );
  return queryOptions({
    queryKey: ["tracker", project, query],
    queryFn: async () => {
      const { data, error } = await api.GET("/api/v1/projects/{project}/tracker", {
        params: { path: { project }, query },
      });
      if (error) {
        throw new Error(`could not read the tracker of ${project}`, { cause: error });
      }
      return data;
    },
    staleTime: Infinity, // the links only change with the search
  });
}

/** One task as its tracker has it now, with its relations, its place in the queue, what it needs and its runs. */
export function taskQuery(project: string, key: string) {
  return queryOptions({
    queryKey: ["tasks", project, "one", key],
    queryFn: async () => {
      const { data, error, response } = await api.GET("/api/v1/projects/{project}/tasks/{key}", {
        params: { path: { project, key } },
      });
      if (error) {
        throw new TaskReadError(key, response.status, error);
      }
      return data;
    },
    // a refusal (an unknown or malformed key, no access) answers the same again: shown at once, not after the backoff
    retry: (failures, error) => !(error instanceof TaskReadError && error.refused) && failures < 3,
  });
}

/** A task the API would not give: `refused` when it answered 4xx, which asking again will not change. */
export class TaskReadError extends Error {
  readonly refused: boolean;
  constructor(key: string, status: number, cause: unknown) {
    super(`could not load task ${key}`, { cause });
    this.refused = status >= 400 && status < 500;
  }
}

/** The task as a list of the mirror has it, from whichever list of the project is in the cache. */
function mirrored(client: QueryClient, project: string, key: string): Task | undefined {
  const wanted = key.toLowerCase();
  for (const [, list] of client.getQueriesData<Task[]>({ queryKey: ["tasks", project, "list"] })) {
    const found = list?.find((task) => task.key.toLowerCase() === wanted);
    if (found) return found;
  }
  return undefined;
}

/** A task's page from its mirrored row: what the tracker alone holds (its body, its runs, its needs) is not there yet. */
function fromMirror(task: Task): TaskDetail {
  return { ...task, body: "", acceptance_criteria: [], runs: [], needs: null };
}

/**
 * One task, shown at once from fact's copy (the mirror's list, read as well if it is not in the cache) while the live
 * read from its tracker is on its way (`isPlaceholderData`); it updates in place when that arrives. An internal task
 * has no tracker: its page is read from fact alone, with no placeholder.
 */
export function useTask(project: string, key: string) {
  const client = useQueryClient();
  useQuery(tasksQuery(project)); // the mirror's copy, quick: it seeds the placeholder below once it arrives
  return useQuery({
    ...taskQuery(project, key),
    placeholderData: () => {
      if (isInternalKey(key)) return undefined;
      const found = mirrored(client, project, key);
      return found && fromMirror(found);
    },
  });
}

export function useRefetchTasks() {
  const client = useQueryClient();
  return () =>
    Promise.all([
      client.invalidateQueries({ queryKey: ["tasks"] }),
      client.invalidateQueries({ queryKey: ["runs"] }),
      client.invalidateQueries({ queryKey: ["notifications"] }),
    ]);
}

/** Start the project's workflow for the task, as a person (`POST /runs`). */
async function startRun(project: string, taskKey: string, instructions = "") {
  const { data, error, response } = await api.POST("/api/v1/runs", {
    body: {
      task_key: taskKey,
      project,
      override_deps: false,
      scheduled: false,
      handoff: true,
      instructions,
    },
  });
  if (!response.ok || !data) throw refusal(error, response);
  return data;
}

/** Run now on one project's task, with instructions for the run (empty: none). */
export function useStartRun(project: string) {
  const refetch = useRefetchTasks();
  return useMutation({
    mutationFn: ({ taskKey, instructions }: { taskKey: string; instructions?: string }) =>
      startRun(project, taskKey, instructions),
    onSuccess: refetch,
  });
}

/** Mark planned: turn a scheduled task off (`fact:planned` on its row), so it ignores its fires. */
export function useMarkPlanned(project: string) {
  const refetch = useRefetchTasks();
  return useMutation({
    mutationFn: async (key: string) => {
      const { data, error, response } = await api.POST(
        "/api/v1/projects/{project}/tasks/{key}/planned",
        { params: { path: { project, key } } },
      );
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: refetch,
  });
}

/** Mark ready: add `fact:ready` to the issue (dropping `fact:planned`), or turn a scheduled task back on. */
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

/**
 * Release the task's hold: remove `fact:needs-human`, so the scheduler may start it again (Done, Reschedule); on a
 * human task, Done closes it as completed (no instructions: no run follows).
 */
export function useReleaseTask(project: string) {
  const refetch = useRefetchTasks();
  return useMutation({
    /** Release `key`, with instructions for its next run (empty: none). */
    mutationFn: async ({ key, instructions }: { key: string; instructions: string }) => {
      const { data, error, response } = await api.POST(
        "/api/v1/projects/{project}/tasks/{key}/release",
        { params: { path: { project, key } }, body: { instructions } },
      );
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: refetch,
  });
}

/**
 * Drop the task: close it as not planned (an issue `not_planned` with fact[bot]'s comment, an internal task `dropped`),
 * with the person's optional note. The API refuses (409) a task Drop is not offered on. `chat`: the task's chat answers
 * it, so its hold and the chat's own run refuse nothing (docs/spec/planning-sessions.md, An answer).
 */
export function useDropTask(project: string) {
  const refetch = useRefetchTasks();
  return useMutation({
    /** Drop `key`, with why (empty: no note). */
    mutationFn: async ({
      key,
      note,
      chat = false,
    }: {
      key: string;
      note: string;
      chat?: boolean;
    }) => {
      const { data, error, response } = await api.POST(
        "/api/v1/projects/{project}/tasks/{key}/drop",
        { params: { path: { project, key } }, body: { note, chat } },
      );
      if (!response.ok || !data) throw refusal(error, response);
      return data;
    },
    onSuccess: refetch,
  });
}

const READY_LABEL = "fact:ready";
const IDEA_LABEL = "fact:idea";
const HUMAN_LABEL = "type:human";

type RunNowFields = Pick<Task, "state" | "labels" | "blocked_by" | "schedule">;

function marked(task: Pick<Task, "labels">): boolean {
  return task.labels.some((label) => label.toLowerCase() === READY_LABEL);
}

/**
 * Whether Run now may start the task: marked ready with nothing blocking it (no ancestor not ready, every
 * dependency done) and no run going. A task held for a person does not: its Needs you card releases it first.
 */
export function canRunNow(task: RunNowFields): boolean {
  if (task.blocked_by.length > 0 || isHuman(task)) return false;
  // a scheduled task is due or not ("planned" until its next fire): Run now starts it either way
  if (task.schedule) return task.state === "ready" || task.state === "planned";
  return task.state === "ready" && marked(task);
}

/** Whether the task is an idea (`fact:idea`): it needs a planning session, and is never marked ready nor run. */
export function isIdea(task: Pick<Task, "labels">): boolean {
  return task.labels.some((label) => label.toLowerCase() === IDEA_LABEL);
}

/**
 * Whether the task is a human task (`type:human`, docs/spec/planning.md, Human tasks): only a person does it, fact
 * never runs it nor marks it ready, and Done on its card closes it.
 */
export function isHuman(task: Pick<Task, "labels">): boolean {
  return task.labels.some((label) => label.toLowerCase() === HUMAN_LABEL);
}

/**
 * Whether Mark ready has something to do: an open task not yet marked ready, or a scheduled task switched off; never
 * an idea, which needs planning first, nor a human task (the API refuses both, 409).
 */
export function canMarkReady(task: Pick<Task, "state" | "labels" | "schedule">): boolean {
  if (task.schedule) return isScheduleOff(task);
  return task.state !== "closed" && !marked(task) && !isIdea(task) && !isHuman(task);
}

/** The states Drop is offered in (docs/spec/ui-tasks.md, Drop): a hold is a ready task's detail. */
const DROPPABLE = new Set(["idea", "planned", "ready"]);

/**
 * Whether Drop is offered on the task: an `Idea`, `Planned` or `Ready` one (so no run going, no planning run open,
 * not held for a person, not in review, not closed), never a scheduled task (its Ready switch turns it off) nor a
 * planning session task (Discard ends it). The API checks it again, afresh.
 */
export function canDrop(task: Task): boolean {
  if (task.schedule || isSessionTaskKey(task.key)) return false;
  return DROPPABLE.has(taskStatus(task).state);
}

/** Why Run now cannot start the task, in a few words; undefined when it can. */
export function runNowBlocker(task: RunNowFields): string | undefined {
  if (canRunNow(task)) return undefined;
  if (task.state === "closed") return "The task is closed";
  if (isHuman(task)) return "A task for a person: fact never runs it";
  if (task.state === "needs_human") return "This task needs you before it can run";
  if (task.blocked_by.length > 0) return `Waiting on ${task.blocked_by.join(", ")}`;
  return "Mark the task ready first";
}
