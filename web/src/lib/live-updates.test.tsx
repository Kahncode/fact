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
import { expect, test } from "vitest";

import { usePageLiveUpdates } from "@/lib/live-updates";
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

  // a run's page follows its project: its tabs count the project's chats
  const router = renderAt("/projects/demo/runs/r1");
  await expect
    .poll(() => streams.map((each) => each.topics))
    .toEqual([["project:demo", "notifications"]]);

  await router.navigate({ to: "/projects/$project/tasks", params: { project: "other" } });

  await expect
    .poll(() => streams.map((each) => each.topics))
    .toEqual([
      ["project:demo", "notifications"],
      ["project:other", "notifications"],
    ]);
  await expect.poll(() => streams.map((each) => each.closed)).toEqual([true, false]);
});
