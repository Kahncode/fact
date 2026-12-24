import {
  useQueryClient,
  type InvalidateQueryFilters,
  type QueryClient,
  type QueryKey,
} from "@tanstack/react-query";
import { useParams } from "@tanstack/react-router";
import { useEffect } from "react";

import type { Schemas } from "@/api/client";

// The app's one `EventSource` (docs/spec/ui.md, Frontend tech): `/api/v1/stream` sends a hint
// `{type, id, project, run}` for each changed run, step, notification or project; the client refetches what shows it.
// A run writes its rows many times a second while an agent works, so the hints are coalesced (at most one refetch of a
// query key per `COALESCE_MS`, after the window, so the last hint is never lost) and narrowed (a step hint refetches its
// run's own reads, not every list of runs). Insights reads every run of its period, so its numbers wait longer: at most
// one refetch per `INSIGHTS_COALESCE_MS` (docs/spec/ui-insights.md, Fresh enough), and the list of projects 10 s. There is no replay, so after the
// stream was lost every query refetches at once when it is back. The stream sends only the hints of the topics it names
// (docs/spec/access.md, Auth): the page's, so it moves when the page changes.

const STREAM_PATH = "/api/v1/stream";
const RECONNECT_MS = 5_000; // after a refused connection; a dropped one the browser retries by itself
/** The window a burst of hints for one query key refetches it once in, at its end. */
export const COALESCE_MS = 1_000;
/** The same window for the list of projects, which every page shows and a run's or a notification's change may alter. */
export const PROJECTS_COALESCE_MS = 10_000;
/** The same window for the Insights numbers, whose every load reads all the runs of the period. */
export const INSIGHTS_COALESCE_MS = 5 * 60_000;

type ChangeType = Schemas["ChangeType"];
type Change = Schemas["ChangeEvent"];
type TaskRef =
  { id?: string; last_run?: { id: string } | null; runs?: { id: string }[] } | undefined;

const CHANGE_TYPES: readonly ChangeType[] = ["run", "step", "notification", "project"];

function parseChange(data: unknown): Change | undefined {
  try {
    const change = JSON.parse(String(data)) as Partial<Change>;
    return change.type && CHANGE_TYPES.includes(change.type) ? (change as Change) : undefined;
  } catch {
    return undefined;
  }
}

/**
 * A refetch the hint asks: `key` names it for coalescing, `filters` say which queries it invalidates, `windowMs` is its
 * window when not `COALESCE_MS`.
 */
interface Target {
  key: string;
  filters: InvalidateQueryFilters;
  windowMs?: number;
}

function byKey(queryKey: QueryKey): Target {
  return { key: JSON.stringify(queryKey), filters: { queryKey } };
}

/** The list of projects alone, never one's own reads: whether each is starved follows its runs and its problems. */
const PROJECT_LIST: Target = {
  key: "project-list",
  filters: { queryKey: ["projects"], exact: true },
  windowMs: PROJECTS_COALESCE_MS,
};

/** A run's own reads: its page (steps included), its live status, the other copy of its detail. */
function runTargets(run: string): Target[] {
  return [byKey(["runs", "detail", run]), byKey(["runs", "status", run]), byKey(["runs", run])];
}

/** Whether the run is one of the cached task's (its runs, its last run). */
function runOf(task: TaskRef, run: string): boolean {
  return task?.last_run?.id === run || (task?.runs ?? []).some((each) => each.id === run);
}

/**
 * Whether a run hint is about the open task `[project, key]`: a run its page shows, or a run no cached task holds (a
 * run just started may be its). A run the lists give to another task, or of another project, is not.
 */
function aboutTask(client: QueryClient, queryKey: QueryKey, change: Change): boolean {
  const project = queryKey[1];
  if (change.project && project !== undefined && change.project !== project) return false;
  const run = change.run ?? change.id;
  if (runOf(client.getQueryData<TaskRef>(queryKey), run)) return true;
  const known = client
    .getQueriesData({ queryKey: ["tasks"] })
    .flatMap(([, data]) => (Array.isArray(data) ? (data as TaskRef[]) : [data as TaskRef]))
    .some((task) => runOf(task, run));
  return !known;
}

/** The queries a hint makes stale. */
function targets(client: QueryClient, change: Change): Target[] {
  switch (change.type) {
    case "step":
      // a turn's reply is a step: the chats lists move its chat up and say whose turn it is
      return change.run ? [...runTargets(change.run), byKey(["runs", "chats"])] : [];
    case "run": {
      const details = client
        .getQueryCache()
        .findAll({ queryKey: ["tasks"], predicate: (query) => query.queryKey[2] === "one" })
        .filter((query) => aboutTask(client, query.queryKey, change))
        .map((query) => byKey(query.queryKey));
      return [
        byKey(["runs"]),
        {
          key: "tasks-but-one",
          filters: { queryKey: ["tasks"], predicate: (query) => query.queryKey[2] !== "one" },
        },
        ...details,
        PROJECT_LIST,
        { ...byKey(["insights"]), windowMs: INSIGHTS_COALESCE_MS },
      ];
    }
    case "notification":
      return [byKey(["notifications"]), PROJECT_LIST];
    case "project":
      return [byKey(["projects"])];
  }
}

/**
 * The stream topics of the page at these route parameters: a run page's run (its steps included), a project page's
 * project, else `home` (every project's hints: Home, the global inbox, the Runs and Projects pages). Every page but
 * `home`, which has them already, adds `notifications`: the shell's badge is about every
 * project, whatever page shows.
 */
export function pageTopics(params: {
  project?: string | undefined;
  runId?: string | undefined;
  /** A public view (`@/lib/access`): its project's topic alone, the only one an anonymous stream may name. */
  readOnly?: boolean;
}): string[] {
  if (params.readOnly && params.project) return [`project:${params.project}`];
  if (params.runId) {
    return [`run:${params.runId}`, "notifications"];
  }
  if (!params.project) return ["home"];
  return [`project:${params.project}`, "notifications"];
}

/** Follows the topics of the page the router shows, reconnecting when they change. */
export function usePageLiveUpdates(readOnly = false) {
  const { project, runId } = useParams({ strict: false });
  useLiveUpdates(pageTopics({ project, runId, readOnly }));
}

function streamUrl(topics: readonly string[]): URL {
  const url = new URL(STREAM_PATH, window.location.origin);
  for (const topic of topics) {
    url.searchParams.append("topic", topic);
  }
  return url;
}

/**
 * Opens the stream of `topics` for as long as the component that calls it is mounted; new topics close it and open
 * another, so there is one stream at a time.
 */
export function useLiveUpdates(topics: readonly string[]) {
  const client = useQueryClient();
  const key = JSON.stringify(topics);
  useEffect(() => {
    const named = JSON.parse(key) as string[];
    let source: EventSource | undefined;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let lost = false;
    const pending = new Map<string, ReturnType<typeof setTimeout>>();

    // the first hint for a key starts its window; the ones after it join it; the window's end refetches
    const refetch = (change: Change) => {
      for (const target of targets(client, change)) {
        if (pending.has(target.key)) continue;
        pending.set(
          target.key,
          setTimeout(() => {
            pending.delete(target.key);
            void client.invalidateQueries(target.filters);
          }, target.windowMs ?? COALESCE_MS),
        );
      }
    };

    const connect = () => {
      const stream = new EventSource(streamUrl(named));
      source = stream;
      stream.onopen = () => {
        if (lost) {
          lost = false;
          for (const timer of pending.values()) clearTimeout(timer);
          pending.clear();
          void client.invalidateQueries();
        }
      };
      stream.onmessage = (event: MessageEvent) => {
        const change = parseChange(event.data);
        if (change) {
          refetch(change);
        }
      };
      stream.onerror = () => {
        lost = true;
        if (stream.readyState === EventSource.CLOSED) {
          retry = setTimeout(connect, RECONNECT_MS);
        }
      };
    };

    connect();
    return () => {
      clearTimeout(retry);
      for (const timer of pending.values()) clearTimeout(timer);
      source?.close();
    };
  }, [client, key]);
}
