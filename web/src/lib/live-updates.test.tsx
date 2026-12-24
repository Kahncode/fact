import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import {
  createMemoryHistory,
  createRootRoute,
  createRoute,
  createRouter,
  Outlet,
  RouterProvider,
} from "@tanstack/react-router";
import { render } from "@testing-library/react";
import { sse } from "msw";
import { afterEach, expect, test, vi } from "vitest";

import {
  COALESCE_MS,
  INSIGHTS_COALESCE_MS,
  PROJECTS_COALESCE_MS,
  useLiveUpdates,
  usePageLiveUpdates,
} from "@/lib/live-updates";
import { server } from "@/test/server";

// The shell's stream follows the page: the routes here have the app's paths, their pages empty.
function renderAt(path: string) {
  const root = createRootRoute({
    component: function Shell() {
      usePageLiveUpdates();
      return <Outlet />;
    },
  });
  const project = createRoute({ getParentRoute: () => root, path: "/projects/$project" });
  const run = createRoute({ getParentRoute: () => project, path: "runs/$runId" });
  const tasks = createRoute({ getParentRoute: () => project, path: "tasks" });
  const router = createRouter({
    routeTree: root.addChildren([project.addChildren([run, tasks])]),
    history: createMemoryHistory({ initialEntries: [path] }),
  });
  const client = new QueryClient();
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return router;
}

test("the stream subscribes to the page's topics and moves with the page", async () => {
  const streams: { topics: string[]; closed: boolean }[] = [];
  server.use(
    sse(`${window.location.origin}/api/v1/stream`, ({ request, client }) => {
      const stream = { topics: new URL(request.url).searchParams.getAll("topic"), closed: false };
      streams.push(stream);
      request.signal.addEventListener("abort", () => {
        stream.closed = true;
      });
      client.send({ retry: 10_000 });
    }),
  );

  const router = renderAt("/projects/demo/runs/r1");
  await expect
    .poll(() => streams.map((each) => each.topics))
    .toEqual([["run:r1", "notifications"]]);

  await router.navigate({ to: "/projects/$project/tasks", params: { project: "other" } });

  await expect
    .poll(() => streams.map((each) => each.topics))
    .toEqual([
      ["run:r1", "notifications"],
      ["project:other", "notifications"],
    ]);
  await expect.poll(() => streams.map((each) => each.closed)).toEqual([true, false]);
});

// The hook's refetches, seen as the invalidations of queries put in the cache by hand.
function streamWithHints() {
  vi.useFakeTimers({ toFake: ["setTimeout", "clearTimeout"] });
  const timers = vi.spyOn(globalThis, "setTimeout");
  let send: ((change: object) => void) | undefined;
  let drop: (() => void) | undefined;
  let opened = 0;
  server.use(
    sse(`${window.location.origin}/api/v1/stream`, ({ client }) => {
      opened += 1;
      send = (change) => {
        client.send({ data: JSON.stringify(change) });
      };
      drop = () => {
        client.close();
      };
      client.send({ retry: 10 });
    }),
  );
  // no garbage collection timers: the test counts the hook's
  const client = new QueryClient({ defaultOptions: { queries: { gcTime: Infinity } } });
  const invalidated = new Map<string, number>();
  client.getQueryCache().subscribe((event) => {
    if (event.type === "updated" && event.action.type === "invalidate") {
      invalidated.set(event.query.queryHash, (invalidated.get(event.query.queryHash) ?? 0) + 1);
    }
  });
  function Live() {
    useLiveUpdates(["home"]);
    return null;
  }
  render(
    <QueryClientProvider client={client}>
      <Live />
    </QueryClientProvider>,
  );
  const count = (queryKey: unknown[]) => invalidated.get(JSON.stringify(queryKey)) ?? 0;
  return {
    client,
    count,
    opened: () => opened,
    /** How many 1 second windows the hook has opened so far: a hint it took opens one per key not pending. */
    windows: () => timers.mock.calls.filter(([, delay]) => delay === COALESCE_MS).length,
    ready: () => expect.poll(() => send !== undefined).toBe(true),
    send: (change: object) => send?.(change),
    drop: () => drop?.(),
  };
}

afterEach(() => {
  vi.useRealTimers();
});

const RUNS_LIST = ["runs", "list", { page: 1 }];
const DETAIL = ["runs", "detail", "r1"];
const CHATS = ["runs", "chats", "demo"];

test("a burst of hints refetches a key once, after the window, and a later hint again", async () => {
  const live = streamWithHints();
  live.client.setQueryData(DETAIL, {});
  await live.ready();

  for (let each = 0; each < 5; each += 1) {
    live.send({ type: "step", id: `s${String(each)}`, project: "demo", run: "r1" });
  }
  await expect.poll(() => live.windows()).toBe(4); // the run's detail, status and other detail, and the chats
  expect(live.count(DETAIL)).toBe(0);
  vi.advanceTimersByTime(COALESCE_MS);
  expect(live.count(DETAIL)).toBe(1);
  live.client.setQueryData(DETAIL, {}); // refetched: an invalidated query is not invalidated again

  live.send({ type: "step", id: "s5", project: "demo", run: "r1" });
  await expect.poll(() => live.windows()).toBe(8);
  vi.advanceTimersByTime(COALESCE_MS);
  expect(live.count(DETAIL)).toBe(2);
});

test("a step hint refetches its run's reads and the chats, not the lists of runs nor insights", async () => {
  const live = streamWithHints();
  for (const key of [
    DETAIL,
    ["runs", "detail", "r2"],
    RUNS_LIST,
    ["insights", "demo", "project", "7d"],
    CHATS,
  ]) {
    live.client.setQueryData(key, {});
  }
  await live.ready();

  live.send({ type: "step", id: "s1", project: "demo", run: "r1" });
  await expect.poll(() => live.windows()).toBe(4);
  vi.advanceTimersByTime(COALESCE_MS);

  expect(live.count(DETAIL)).toBe(1);
  expect(live.count(["runs", "detail", "r2"])).toBe(0);
  expect(live.count(RUNS_LIST)).toBe(0);
  expect(live.count(["insights", "demo", "project", "7d"])).toBe(0);
  expect(live.count(CHATS)).toBe(1); // a turn's reply moves its chat up
});

test("a run hint refetches the open task's page only for a run of that task", async () => {
  const live = streamWithHints();
  const open = ["tasks", "demo", "one", "gh:o/r#1"];
  const list = ["tasks", "demo", "list"];
  live.client.setQueryData(open, { key: "gh:o/r#1", runs: [{ id: "r1" }], last_run: { id: "r1" } });
  live.client.setQueryData(list, [
    { key: "gh:o/r#1", last_run: { id: "r1" } },
    { key: "gh:o/r#2", last_run: { id: "r2" } },
  ]);
  await live.ready();

  live.send({ type: "run", id: "r2", project: "demo", run: "r2" });
  await expect.poll(() => live.windows()).toBe(2); // runs, the task lists
  vi.advanceTimersByTime(COALESCE_MS);
  expect(live.count(open)).toBe(0);
  expect(live.count(list)).toBe(1);

  live.send({ type: "run", id: "r1", project: "demo", run: "r1" });
  await expect.poll(() => live.windows()).toBe(5); // and the open task's page
  vi.advanceTimersByTime(COALESCE_MS);
  expect(live.count(open)).toBe(1);
});

test("run hints refetch the insights once per 5 minutes, at the end, and the lists of runs after 1 second", async () => {
  const live = streamWithHints();
  const insights = ["insights", "demo", "project", "7d"];
  live.client.setQueryData(insights, {});
  await live.ready();

  for (let each = 1; each <= 3; each += 1) {
    live.client.setQueryData(RUNS_LIST, {});
    live.send({ type: "run", id: "r1", project: "demo", run: "r1" });
    await expect.poll(() => live.windows()).toBe(2 * each); // runs, the task lists
    vi.advanceTimersByTime(COALESCE_MS);
    expect(live.count(RUNS_LIST)).toBe(each);
  }
  // each poll above moves the fake clock too, by a second at most: the margin holds them all
  const margin = 30_000;
  vi.advanceTimersByTime(INSIGHTS_COALESCE_MS - margin);
  expect(live.count(insights)).toBe(0);
  vi.advanceTimersByTime(margin);
  expect(live.count(insights)).toBe(1);
  live.client.setQueryData(insights, {}); // refetched: with no hint since, nothing refetches it again
  vi.advanceTimersByTime(INSIGHTS_COALESCE_MS);
  expect(live.count(insights)).toBe(1);
});

test.each(["run", "notification"])(
  "a %s hint refetches the list of projects, whose starved ones it may change, and no project's own reads",
  async (type) => {
    const live = streamWithHints();
    live.client.setQueryData(["projects"], []);
    live.client.setQueryData(["projects", "demo"], {});
    await live.ready();

    live.send({ type, id: "1", project: "demo", run: "r1" });
    await expect.poll(() => live.windows()).toBeGreaterThan(0);
    vi.advanceTimersByTime(PROJECTS_COALESCE_MS);

    expect(live.count(["projects"])).toBe(1);
    expect(live.count(["projects", "demo"])).toBe(0);
  },
);

test("after the stream was lost every query refetches at once", async () => {
  const live = streamWithHints();
  live.client.setQueryData(RUNS_LIST, {});
  live.client.setQueryData(["projects"], []);
  await live.ready();

  live.drop();

  await expect.poll(() => live.opened()).toBe(2);
  await expect.poll(() => live.count(RUNS_LIST)).toBe(1);
  expect(live.count(["projects"])).toBe(1);
});
