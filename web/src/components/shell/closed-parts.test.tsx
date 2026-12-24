import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { render, screen } from "@testing-library/react";
import { HttpResponse, sse } from "msw";
import { expect, test } from "vitest";

import { routeTree } from "@/router";
import { http, server } from "@/test/server";

// What the shell around a page reads (docs/spec/ui.md, How fresh a page is): its counts as counts, and nothing of the
// menus that are closed.

const PROJECT = {
  id: 1,
  name: "demo",
  home_repo: "example/demo",
  repositories: [],
  status: "active",
  paused: false,
  visibility: "private",
  access: "write",
  open_runs: 0,
  quiet: false,
  first_sync_requested: false,
  starved: false,
};

/** Each count the shell shows, as its own read. */
const COUNTS = [
  "/api/v1/projects/demo/chat-count",
  "/api/v1/chat-count",
  "/api/v1/needs-you-counts",
  "/api/v1/notifications?limit=0", // the badge
];

test("a project page shows its counts and loads no chat list, no inbox and no projects' activity", async () => {
  const read: string[] = [];
  let allRead: () => void = () => undefined;
  const countsRead = new Promise<void>((resolve) => {
    allRead = resolve;
  });
  server.use(
    sse(`${window.location.origin}/api/v1/stream`, ({ client }) => {
      client.send({ retry: 10_000 });
    }),
    http.untyped.get("/api/v1/*", ({ request }) => {
      const { pathname, search } = new URL(request.url);
      read.push(pathname + search);
      if (COUNTS.every((path) => read.includes(path))) allRead();
      const answers: Record<string, unknown> = {
        "/api/v1/auth/session": { auth_class: "user", name: "Ada" },
        "/api/v1/projects/demo": PROJECT,
        "/api/v1/projects/demo/task-queue": { groups: [], optimistic: 0, open_tasks: 0 },
        "/api/v1/projects/demo/chat-count": { your_turn: 3 },
        "/api/v1/chat-count": { your_turn: 5 },
        "/api/v1/needs-you-counts": [{ project: "demo", tasks: 2 }],
        "/api/v1/notifications": { items: [], count: 4 },
      };
      const answer = answers[pathname];
      return answer ? HttpResponse.json(answer) : new HttpResponse(null, { status: 404 });
    }),
  );
  const router = createRouter({
    routeTree,
    history: createMemoryHistory({ initialEntries: ["/projects/demo/tasks"] }),
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );

  // The page asks for its counts only once it is loaded and the session known: a `findBy` from the start would time all
  // of that against its one second.
  await countsRead;
  expect(await screen.findByLabelText("3 your turn")).toBeInTheDocument();
  expect(await screen.findByRole("link", { name: "Chats, 5 your turn" })).toBeInTheDocument();
  expect(await screen.findByRole("button", { name: /demo.*2\s*need you/ })).toBeInTheDocument();
  expect(await screen.findByText("No open tasks")).toBeInTheDocument();
  expect(
    read.filter((path) => /\/chats|project-activity|notifications(?!\?limit=0)/.test(path)),
  ).toEqual([]);
  expect(read).not.toContain("/api/v1/projects");
});
