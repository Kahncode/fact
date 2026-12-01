import { useQueryClient, type QueryClient, type QueryKey } from "@tanstack/react-query";
import { useLocation, useParams } from "@tanstack/react-router";
import { useEffect } from "react";

import type { Schemas } from "@/api/client";
import { FACTORY_PROJECT } from "@/lib/factory";
import { isOnboardingPath } from "@/lib/onboarding";

// The app's one `EventSource` (docs/spec/11-ui-and-notifications.md, Frontend tech): `/api/v1/stream` sends a hint
// `{type, id, project, run}` for each changed run, step, notification or project; the client refetches what shows it.
// There is no replay, so after the stream was lost every query refetches once it is back. The stream sends only the
// hints of the topics it names (docs/spec/19-cloud.md, Auth): the page's, so it moves when the page changes.

const STREAM_PATH = "/api/v1/stream";
const RECONNECT_MS = 5_000; // after a refused connection; a dropped one the browser retries by itself

type ChangeType = Schemas["ChangeType"];

const REFETCH: Record<ChangeType, readonly QueryKey[]> = {
  run: [["runs"], ["tasks"], ["insights"]],
  step: [["runs"], ["steps"], ["insights"]],
  notification: [["notifications"]],
  project: [["projects"]],
};

function changeType(data: unknown): ChangeType | undefined {
  try {
    const change = JSON.parse(String(data)) as Partial<Schemas["ChangeEvent"]>;
    return change.type && change.type in REFETCH ? change.type : undefined;
  } catch {
    return undefined;
  }
}

function refetch(client: QueryClient, type: ChangeType) {
  for (const queryKey of REFETCH[type]) {
    void client.invalidateQueries({ queryKey });
  }
}

/**
 * The stream topics of the page at these route parameters: a run page's run (its steps included), a project page's
 * project, else `home` (every project's hints: Home, the global inbox, the Runs and Projects pages). Every page but
 * `home`, which has them already, adds `notifications`: the shell's badge and desktop notifications are about every
 * project, whatever page shows. An onboarding view adds the factory project's: its run is the factory's.
 */
export function pageTopics(params: {
  project?: string | undefined;
  runId?: string | undefined;
  onboarding?: boolean;
}): string[] {
  if (params.runId) {
    return [`run:${params.runId}`, "notifications"];
  }
  if (!params.project) return ["home"];
  const factory = params.onboarding ? [`project:${FACTORY_PROJECT}`] : [];
  return [`project:${params.project}`, ...factory, "notifications"];
}

/** Follows the topics of the page the router shows, reconnecting when they change. */
export function usePageLiveUpdates() {
  const { project, runId } = useParams({ strict: false });
  const { pathname } = useLocation();
  useLiveUpdates(pageTopics({ project, runId, onboarding: isOnboardingPath(pathname) }));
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

    const connect = () => {
      const stream = new EventSource(streamUrl(named));
      source = stream;
      stream.onopen = () => {
        if (lost) {
          lost = false;
          void client.invalidateQueries();
        }
      };
      stream.onmessage = (event: MessageEvent) => {
        const type = changeType(event.data);
        if (type) {
          refetch(client, type);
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
      source?.close();
    };
  }, [client, key]);
}
