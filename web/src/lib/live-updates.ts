import { useQueryClient, type QueryClient, type QueryKey } from "@tanstack/react-query";
import { useEffect } from "react";

import type { Schemas } from "@/api/client";

// The app's one `EventSource` (docs/spec/11-ui-and-notifications.md, Frontend tech): `/api/v1/stream` sends a hint
// `{type, id, project}` for each changed run, step, notification or project; the client refetches what shows it.
// There is no replay, so after the stream was lost every query refetches once it is back.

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

/** Opens the stream for as long as the component that calls it is mounted. */
export function useLiveUpdates() {
  const client = useQueryClient();
  useEffect(() => {
    let source: EventSource | undefined;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let lost = false;

    const connect = () => {
      const stream = new EventSource(new URL(STREAM_PATH, window.location.origin));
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
  }, [client]);
}
