import { QueryClientProvider, QueryObserver, type QueryKey } from "@tanstack/react-query";
import { act, render } from "@testing-library/react";
import { afterEach, beforeEach, vi } from "vitest";

import { useLiveUpdates } from "@/lib/live-updates";
import { createQueryClient } from "@/lib/query-client";
import type { Change } from "@/lib/refresh-groups";

// A page on the app's own cache with a fake stream, for the tests of what an open page reads again: each query it would
// show is observed, and its reads counted.

/** The page's stream, opened, dropped and fed by the test. */
export class Stream {
  static readonly CLOSED = 2;
  static opened: Stream[] = [];
  readyState = 1;
  onopen?: () => void;
  onmessage?: (event: { data: string }) => void;
  onerror?: () => void;
  constructor() {
    Stream.opened.push(this);
  }
  close() {
    this.readyState = Stream.CLOSED;
  }
}

export function stream(): Stream {
  const last = Stream.opened.at(-1);
  if (!last) throw new Error("no stream is open");
  return last;
}

export function hint(change: Pick<Change, "type" | "id"> & Partial<Change>) {
  stream().onmessage?.({ data: JSON.stringify({ project: "demo", ...change }) });
}

/** The run `id` changed: its row, or a message recorded in its conversation. */
export function runHint(id: string, project = "demo") {
  hint({ type: "run", id, run: id, project });
}

let visibility: DocumentVisibilityState;

export function setVisibility(state: DocumentVisibilityState) {
  visibility = state;
  act(() => {
    document.dispatchEvent(new Event("visibilitychange", { bubbles: true }));
  });
}

export async function pass(ms: number) {
  await act(() => vi.advanceTimersByTimeAsync(ms));
}

/** Give each test of the file fake timers, a fake stream and a visible tab. */
export function setUpStream() {
  beforeEach(() => {
    vi.useFakeTimers();
    Stream.opened = [];
    vi.stubGlobal("EventSource", Stream);
    visibility = "visible";
    vi.spyOn(document, "visibilityState", "get").mockImplementation(() => visibility);
  });

  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
    vi.restoreAllMocks();
  });
}

/** A page showing the queries of `shown` (key and what it reads), its stream open; `reads` counts from there. */
export async function page(shown: readonly { key: QueryKey; data?: unknown; poll?: number }[]) {
  const client = createQueryClient();
  const counts = shown.map(() => 0);
  shown.forEach(({ key, data = {}, poll }, at) => {
    new QueryObserver(client, {
      queryKey: key,
      queryFn: () => {
        counts[at] = (counts[at] ?? 0) + 1;
        return data;
      },
      ...(poll !== undefined && { refetchInterval: poll }),
    }).subscribe(() => undefined);
  });
  function Live({ topics }: { topics: string[] }) {
    useLiveUpdates(topics);
    return null;
  }
  const at = (topics: string[]) => (
    <QueryClientProvider client={client}>
      <Live topics={topics} />
    </QueryClientProvider>
  );
  const { rerender } = render(at(["home"]));
  stream().onopen?.();
  await pass(0);
  const first = [...counts];
  return {
    reads: () => counts.map((count, index) => count - (first[index] ?? 0)),
    follow: (topics: string[]) => {
      rerender(at(topics));
    },
  };
}

export const LIST = { key: ["runs", "list", { project: "demo" }] };
export const RUN = { key: ["runs", "detail", "r1"] };
export const OTHER_RUN = { key: ["runs", "detail", "r2"] };
export const INSIGHTS = { key: ["insights", "demo", "project", "7d"] };
export const CHATS = { key: ["runs", "chats", "demo"] };
export const HISTORY = { key: ["runs", "chat-history", "demo", ""] };
export const COUNT = { key: ["runs", "chat-count", "demo"] };
