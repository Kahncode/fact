import { QueryClientProvider, QueryObserver, type QueryKey } from "@tanstack/react-query";
import { act, render } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { useLiveUpdates } from "@/lib/live-updates";
import { createQueryClient } from "@/lib/query-client";
import type { Change } from "@/lib/refresh-groups";
import { API_POLL_MS, SAFETY_NET_MS, WINDOW_MS } from "@/lib/refresh-times";

// What an open page reads again and when (docs/spec/ui.md, How fresh a page is), on the app's own cache: each query a
// page would show is observed, and its reads counted.

/** The page's stream, opened, dropped and fed by the test. */
class Stream {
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

function stream(): Stream {
  const last = Stream.opened.at(-1);
  if (!last) throw new Error("no stream is open");
  return last;
}

function hint(change: Pick<Change, "type" | "id"> & Partial<Change>) {
  stream().onmessage?.({ data: JSON.stringify({ project: "demo", ...change }) });
}

/** The run `id` changed: its row, or a message recorded in its conversation. */
function runHint(id: string, project = "demo") {
  hint({ type: "run", id, run: id, project });
}

let visibility: DocumentVisibilityState;

function setVisibility(state: DocumentVisibilityState) {
  visibility = state;
  act(() => {
    document.dispatchEvent(new Event("visibilitychange", { bubbles: true }));
  });
}

async function pass(ms: number) {
  await act(() => vi.advanceTimersByTimeAsync(ms));
}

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

/** A page showing the queries of `shown` (key and what it reads), its stream open; `reads` counts from there. */
async function page(shown: readonly { key: QueryKey; data?: unknown; poll?: number }[]) {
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

const LIST = { key: ["runs", "list", { project: "demo" }] };
const RUN = { key: ["runs", "detail", "r1"] };
const OTHER_RUN = { key: ["runs", "detail", "r2"] };
const INSIGHTS = { key: ["insights", "demo", "project", "7d"] };
const CHATS = { key: ["runs", "chats", "demo"] };
const COUNT = { key: ["runs", "chat-count", "demo"] };

test("a burst of run hints refetches each query once per window of its group, at its end", async () => {
  const { reads } = await page([RUN, COUNT, LIST, INSIGHTS]);

  runHint("r1");
  await pass(WINDOW_MS.open - 1);
  expect(reads()).toEqual([0, 0, 0, 0]);
  await pass(1);
  expect(reads()).toEqual([1, 0, 0, 0]);

  for (let second = 5; second < 60; second += 1) {
    runHint("r1");
    await pass(1_000);
  }
  expect(reads()).toEqual([12, 6, 2, 0]); // in a minute: every 5, 10 and 30 seconds
  await pass(WINDOW_MS.insights - 60_000);
  expect(reads()[3]).toBe(1);
});

test("a scorer's own task tells the scorers which are held, no other Improve read", async () => {
  const improve = (...rest: string[]) => ({ key: ["runs", "improve", "demo", ...rest] });
  const { reads } = await page([
    improve("scorers"),
    improve("scorers", "judge"),
    improve("scorers", "judge", "weeks", "quality"),
    improve("benchmarks"),
  ]);

  hint({ type: "task", id: "gh:acme/app#1" });
  await pass(WINDOW_MS.list);
  expect(reads()).toEqual([0, 0, 0, 0]);
  hint({ type: "task", id: "fact:demo/scorer-judge" });
  await pass(WINDOW_MS.list);
  expect(reads()).toEqual([1, 1, 0, 0]);
});

test("a hidden tab reads nothing; shown again, what a hint made stale is read once, and nothing without one", async () => {
  const { reads } = await page([RUN, LIST, OTHER_RUN, { key: ["version"], poll: API_POLL_MS }]);

  setVisibility("hidden");
  runHint("r1");
  await pass(WINDOW_MS.list);
  runHint("r1");
  await pass(SAFETY_NET_MS * 2);
  expect(reads()).toEqual([0, 0, 0, 0]);

  setVisibility("visible");
  await pass(0);
  expect(reads()).toEqual([1, 1, 0, 0]);

  setVisibility("hidden");
  await pass(API_POLL_MS / 2);
  setVisibility("visible");
  await pass(0);
  expect(reads()).toEqual([1, 1, 0, 0]);
});

test("coming back before a window ends does not end it sooner", async () => {
  const { reads } = await page([LIST]);

  runHint("r1");
  setVisibility("hidden");
  await pass(1_000);
  setVisibility("visible");
  await pass(WINDOW_MS.list - 1_001);
  expect(reads()).toEqual([0]);
  await pass(1);
  expect(reads()).toEqual([1]);
});

test("a stream lost and back refetches everything at once, or once the tab shows", async () => {
  const { reads } = await page([LIST, OTHER_RUN]);

  stream().onerror?.(); // the browser reconnects by itself
  stream().onopen?.();
  await pass(0);
  expect(reads()).toEqual([1, 1]);

  setVisibility("hidden");
  runHint("r2");
  stream().onerror?.();
  stream().onopen?.();
  await pass(WINDOW_MS.list);
  expect(reads()).toEqual([1, 1]);
  setVisibility("visible");
  await pass(WINDOW_MS.list);
  expect(reads()).toEqual([2, 2]);
});

test("a stream still refused as the tab shows opens at once, and its opening refetches everything once", async () => {
  const { reads } = await page([LIST, OTHER_RUN]);
  setVisibility("hidden");
  runHint("r2");
  await pass(WINDOW_MS.list);
  stream().readyState = Stream.CLOSED;
  stream().onerror?.();

  setVisibility("visible");
  expect(Stream.opened).toHaveLength(2);
  stream().onopen?.();
  await pass(WINDOW_MS.list);
  expect(reads()).toEqual([1, 1]);
});

test("a step hint reads its run and what counts or lists chats, no other run nor list", async () => {
  const { reads } = await page([RUN, CHATS, COUNT, OTHER_RUN, LIST, INSIGHTS]);

  hint({ type: "step", id: "s1", run: "r1" });
  await pass(WINDOW_MS.list);

  expect(reads()).toEqual([1, 1, 1, 0, 0, 0]);
});

test("a message recorded shows in its open chat within 2 seconds: planning, a gate's chat, an AI edit", async () => {
  const { reads } = await page([
    { key: ["runs", "conversation", "r1"] },
    { key: ["runs", "session", "r1"] },
    { key: ["runs", "gate-chat", "gated", "g-1"], data: { run_id: "r1", running: true } },
    { key: ["runs", "edit", "demo"], data: { run_id: "r1", state: "running" } },
    { key: ["runs", "gate-chat", "gated", "g-2"], data: { run_id: null, running: false } }, // it may just have started
    { key: ["runs", "gate-chat", "gated", "g-3"], data: { run_id: "r9", running: true } },
    { key: ["runs", "conversation", "r9"] },
    RUN, // the chat's own run: its state shows with the chat
  ]);

  runHint("r1");
  await pass(2_000);

  expect(reads()).toEqual([1, 1, 1, 1, 1, 0, 0, 1]);
});

test("a run hint reads the open task's page only for a run of that task, and no other project's lists", async () => {
  const one = { key: "gh:o/r#1", last_run: { id: "r1" }, runs: [{ id: "r1" }] };
  const tasks = [one, { key: "gh:o/r#2", last_run: { id: "r2" } }];
  const { reads } = await page([
    { key: ["tasks", "demo", "one", "gh:o/r#1"], data: one },
    { key: ["tasks", "demo", "first", {}, 5], data: { tasks, total: 2 } },
    { key: ["tasks", "other", "scheduled"], data: [] },
  ]);

  runHint("r2");
  await pass(WINDOW_MS.list);
  expect(reads()).toEqual([0, 1, 0]);

  runHint("r1");
  await pass(WINDOW_MS.open);
  expect(reads()).toEqual([1, 1, 0]);
});

test.each(["run", "notification"] as const)(
  "a %s hint reads the list of projects, whose starved ones it may change, as fast as the inbox, and no project's own",
  async (type) => {
    const { reads } = await page([{ key: ["projects"], data: [] }, { key: ["projects", "demo"] }]);

    hint({ type, id: "1", run: "r1" });
    await pass(WINDOW_MS.count);

    expect(reads()).toEqual([1, 0]);
  },
);

test("a task's hint reads the lists of tasks and chats, and its own page alone", async () => {
  const { reads } = await page([
    { key: ["tasks", "demo", "list"], data: [] },
    { key: ["tasks", "demo", "one", "gh:O/r#1"] },
    CHATS,
    { key: ["tasks", "demo", "one", "gh:o/r#2"] },
    RUN,
  ]);

  hint({ type: "task", id: "gh:o/r#1" });
  await pass(WINDOW_MS.list);

  expect(reads()).toEqual([1, 1, 1, 0, 0]);
});

test("what a hint made stale is still read after the page moved to other topics", async () => {
  const { reads, follow } = await page([{ key: ["notifications", "needs-you"] }]);

  hint({ type: "notification", id: "7" });
  await pass(1_000);
  follow(["project:demo", "notifications"]);
  await pass(WINDOW_MS.count);

  expect(reads()).toEqual([1]);
});

test("lists and counts are read again every 5 minutes without a hint, the open run is not", async () => {
  const { reads } = await page([LIST, COUNT, RUN]);

  await pass(SAFETY_NET_MS);

  expect(reads()).toEqual([1, 1, 0]);
});
