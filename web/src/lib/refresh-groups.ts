import type { Query, QueryClient, QueryKey } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import type { TaskFilters } from "@/api/task-list-queries";
import { type OwnRunRead, type RunGroupName, runsKey } from "@/api/runs-key";
import type { RefreshGroup } from "@/lib/refresh-times";
import { isScorerKey } from "@/lib/task-key";

// Which queries a change hint makes stale, and how fast each must show it (docs/spec/ui.md, How fresh a page is). Both
// are read from the query's key, whose first level names the rows it shows (`runs`, `tasks`, `notifications`, ...).

export type Change = Schemas["ChangeEvent"];
type RunRef = { id: string } | null | undefined;
type TaskRef = { last_run?: RunRef; runs?: { id: string }[] } | undefined;
/** What a gate's chat says of its own run. */
type ChatRef = { run_id?: string | null; running?: boolean } | undefined;

/** The second level of the `runs` keys that are no run's own read. */
const RUN_GROUPS: Record<RunGroupName, RefreshGroup> = {
  session: "chat",
  conversation: "chat",
  "gate-chat": "chat",
  "results-chat": "chat",
  "chat-choices": "chat",
  "chat-requests": "chat",
  "chat-count": "count",
  chats: "list",
  "chat-history": "list",
  list: "list",
  preview: "list",
  improve: "list",
  "project-activity": "list",
};
/** The group of a `runs` key: a run's own read is the open run's, as is a name no `runsKey` built. */
function runGroup(name: unknown): RefreshGroup | undefined {
  return (RUN_GROUPS as Partial<Record<string, RefreshGroup>>)[String(name)];
}

/** The `projects` keys a person watches while they set something up: the onboarding page, a runner connecting. */
const WATCHED = new Set<unknown>(["onboarding", "pools"]);

/** How fast the query must show a change; undefined for one no hint is about (the session, a written artifact). */
export function refreshGroup(key: QueryKey): RefreshGroup | undefined {
  const [root, second, third] = key;
  switch (root) {
    case "runs":
      if (second === ("artifact" satisfies OwnRunRead)) return undefined; // written once
      return runGroup(second) ?? "open";
    case "tasks":
      return third === "one" ? "open" : "list";
    case "notifications":
      return "count";
    case "ready-chats":
      return "chat";
    case "projects":
      return WATCHED.has(third) ? "open" : "list";
    case "insights":
      return "insights";
    default:
      return undefined;
  }
}

/** The query's group: its key's, but an open chat's own run (its state, how it ended) is as fresh as the chat. */
export function groupOf(client: QueryClient, { queryKey }: Query): RefreshGroup | undefined {
  const [root, second, run] = queryKey;
  if (root === "runs" && second === "detail") {
    const chat = client.getQueryCache().find({ queryKey: runsKey("conversation", run) });
    if (chat?.isActive()) return "chat";
  }
  return refreshGroup(queryKey);
}

/** The project a key names, where it does at a fixed level; undefined for one across projects. */
function projectOf([root, second, third]: QueryKey): unknown {
  if (root === "notifications") return second === "asks" ? third : undefined;
  if (root !== "runs") return second;
  return ["chats", "chat-count", "chat-history", "results-chat", "improve"].includes(String(second))
    ? third
    : undefined;
}

/** Whether the run is one of the cached task's (its runs, its last run). */
function runOf(task: TaskRef, run: string): boolean {
  return task?.last_run?.id === run || (task?.runs ?? []).some((each) => each.id === run);
}

/** The tasks a `tasks` query holds: a list, a page of one, the pages loaded so far, else one task. */
function tasksIn(data: unknown): TaskRef[] {
  if (Array.isArray(data)) return data as TaskRef[];
  const { pages, tasks } = (data ?? {}) as { pages?: { tasks: TaskRef[] }[]; tasks?: TaskRef[] };
  return pages?.flatMap((page) => page.tasks) ?? tasks ?? [data as TaskRef];
}

/**
 * Whether a run hint is about the open task: a run its page shows, or a run no cached task holds (a run just started
 * may be its). A run the lists give to another task is not.
 */
function aboutTask(client: QueryClient, query: Query, run: string): boolean {
  if (runOf(query.state.data as TaskRef, run)) return true;
  return !client
    .getQueriesData({ queryKey: ["tasks"] })
    .flatMap(([, data]) => tasksIn(data))
    .some((task) => runOf(task, run));
}

/**
 * Whether a run hint may be about a gate's chat: its own run, or any while it has none going (its next
 * one may just have started).
 */
function aboutChat(query: Query, run: string): boolean {
  const chat = query.state.data as ChatRef;
  return !chat?.running || chat.run_id === run;
}

/** Whether a hint about `run`, its row or one of its steps, makes the `runs` query stale. */
function staleByRun(query: Query, run: string, step: boolean): boolean {
  const [, second, third] = query.queryKey;
  switch (second) {
    case "chats": // a turn's reply is a step: it moves its chat up and says whose turn it is
    case "chat-count":
      return true;
    case "detail":
    case "status":
      return third === run;
    case "results-chat": // `third`: the project; the key names no run, so any run may be its chat's
      return !step;
    case "gate-chat": // `third`: the gated run, whose gate step says whether the gate is open
      return third === run || (!step && aboutChat(query, run));
    case "session":
    case "conversation": // a message recorded is its run's hint
    case "scores":
    case "chat-choices":
    case "chat-requests": // one opened or answered is too
      return !step && third === run;
    case "task": {
      const runs = query.state.data as { id: string }[] | undefined;
      return !step && (runs?.some((each) => each.id === run) ?? true);
    }
    case "artifact": // written once
      return false;
    default: // a list of runs
      return !step;
  }
}

/**
 * Whether a task's hint makes the `runs` query stale: a chat is settled as its task closes, Next up counts tasks, and
 * the scorers say which are held, which a scorer's own task tells (`["runs", "improve", <project>, "scorers", <name>]`).
 */
function staleByTask([, second, , view, , part]: QueryKey, task: string): boolean {
  if (second === "improve") return view === "scorers" && part === undefined && isScorerKey(task);
  return [
    "chats",
    "chat-count",
    "chat-history",
    "gate-chat",
    "results-chat",
    "project-activity",
  ].includes(String(second));
}

/** Whether a `tasks` key is of a list filtered on who waits on a person, such as Home's: an answer moves a task in or out. */
function filtersNeedsYou([, , , filters]: QueryKey): boolean {
  return (filters as TaskFilters | undefined)?.needs_you !== undefined;
}

/** Whether the hint makes the query stale. */
export function isStaleBy(client: QueryClient, query: Query, change: Change): boolean {
  const key = query.queryKey;
  const [root] = key;
  const project = projectOf(key);
  // a key across projects (`null`, or none) follows every project's hints
  if (change.project && typeof project === "string" && project !== change.project) return false;
  switch (change.type) {
    case "step":
      return root === "runs" && Boolean(change.run) && staleByRun(query, change.run ?? "", true);
    case "run": {
      const run = change.run ?? change.id;
      if (root === "runs") return staleByRun(query, run, false);
      if (root === "tasks") return key[2] !== "one" || aboutTask(client, query, run);
      return root === "insights";
    }
    case "task":
      if (root === "runs") return staleByTask(key, change.id);
      // Home's rows show their task's title, and its priority orders them
      if (root === "notifications") return key[1] === "asks";
      if (root !== "tasks") return false;
      return key[2] !== "one" || String(key[3]).toLowerCase() === change.id.toLowerCase();
    case "notification":
      return root === "notifications" || (root === "tasks" && filtersNeedsYou(key));
    case "project":
      return root === "projects";
    case "chat":
      return root === "ready-chats";
  }
}
