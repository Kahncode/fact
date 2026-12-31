import { useQueryClient } from "@tanstack/react-query";
import { useParams } from "@tanstack/react-router";
import { useEffect, useState } from "react";

import type { Schemas } from "@/api/client";
import type { Change } from "@/lib/refresh-groups";
import { hidden, StaleQueries } from "@/lib/stale-queries";

// The app's one `EventSource` (docs/spec/ui.md, How fresh a page is): `/api/v1/stream` sends a hint
// `{type, id, project, run}` for each changed run, step, notification, project, task or chat reply, and the client refetches what
// shows it, once per window of its group, and never while the tab is hidden (`@/lib/stale-queries`). There is no
// replay, so after the stream was lost everything refetches when it is back. The stream sends only the hints of the
// topics it names (docs/spec/access.md, Auth): the page's, so it moves when the page changes.

const STREAM_PATH = "/api/v1/stream";
const RECONNECT_MS = 5_000; // after a refused connection; a dropped one the browser retries by itself

const CHANGE_TYPES: readonly Schemas["ChangeType"][] = [
  "run",
  "step",
  "notification",
  "project",
  "task",
  "chat",
];

function parseChange(data: unknown): Change | undefined {
  try {
    const change = JSON.parse(String(data)) as Partial<Change>;
    return change.type && CHANGE_TYPES.includes(change.type) ? (change as Change) : undefined;
  } catch {
    return undefined;
  }
}

/**
 * The stream topics of the page at these route parameters: a project page's project (a run's page too: its tabs count
 * the project's chats), else `home` (every project's hints: Home, the global inbox, the Projects page). Every page but
 * `home`, which has them already, adds `notifications`: the shell's counts, and the cards of the chats that
 * are ready, are about every project, whatever page shows.
 */
export function pageTopics(params: {
  project?: string | undefined;
  /** A public view (`@/lib/access`): its project's topic alone, the only one an anonymous stream may name. */
  readOnly?: boolean;
}): string[] {
  if (params.readOnly && params.project) return [`project:${params.project}`];
  if (!params.project) return ["home"];
  return [`project:${params.project}`, "notifications"];
}

/** Follows the topics of the page the router shows, reconnecting when they change. */
export function usePageLiveUpdates(readOnly = false) {
  const { project } = useParams({ strict: false });
  useLiveUpdates(pageTopics({ project, readOnly }));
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
  // kept across topics: what a hint made stale on one page may still show on the next (the shell's counts)
  const [stale] = useState(() => new StaleQueries(client));
  useEffect(() => {
    return () => {
      stale.stop();
    };
  }, [stale]);
  const key = JSON.stringify(topics);
  useEffect(() => {
    const named = JSON.parse(key) as string[];
    let source: EventSource | undefined;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let lost = false;

    const connect = () => {
      const stream = new EventSource(streamUrl(named));
      source = stream;
      stream.onopen = () => {
        if (lost) {
          lost = false;
          stale.lost();
        }
      };
      stream.onmessage = (event: MessageEvent) => {
        const change = parseChange(event.data);
        if (change) stale.hint(change);
      };
      stream.onerror = () => {
        lost = true;
        if (stream.readyState === EventSource.CLOSED) {
          retry = setTimeout(connect, RECONNECT_MS);
        }
      };
    };
    const onVisibility = () => {
      if (hidden()) return;
      if (!lost) {
        stale.shown();
        return;
      }
      // still lost: the person waits for no retry, and the stream's opening refetches everything
      clearTimeout(retry);
      source?.close();
      connect();
    };

    connect();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      document.removeEventListener("visibilitychange", onVisibility);
      clearTimeout(retry);
      source?.close();
    };
  }, [stale, key]);
}
