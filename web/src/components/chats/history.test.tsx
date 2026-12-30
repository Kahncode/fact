import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { fireEvent, render, screen, within } from "@testing-library/react";
import { HttpResponse, sse } from "msw";
import { expect, test } from "vitest";

import type { EndedChat } from "@/components/chats/model";
import { NARROW_QUERY } from "@/lib/narrow";
import { routeTree } from "@/router";
import { stubMedia } from "@/test/media";
import { http, server } from "@/test/server";

// Chats' History (docs/spec/chat-history.md) at its real addresses, a project's and Home's.

function ended(key: string, over: Partial<EndedChat> = {}): EndedChat {
  return {
    key,
    title: `Chat ${key}`,
    project: "demo",
    workflow: "plan",
    run_id: `run-${key}`,
    outcome: "planned",
    count: 3,
    last_message: `Last of ${key}`,
    passage: null,
    ended_at: "2026-12-01T09:00:00Z",
    ...over,
  };
}

const [ONE, TWO, THREE] = ["fact:demo/plan-1", "gh:o/r#2", "fact:demo/edit-3"] as const;
const FIRST = [ended(ONE), ended(TWO, { outcome: "updated", count: 1 })];
const NEXT = [ended(THREE, { outcome: "pr_merged", count: null, workflow: "edit" })];
const FOUND = ended(TWO, { passage: "…retry the flaky checks…" });

/** The app at `path`: two pages of ended chats, and a search that finds one by `flaky` alone. */
function openApp(path: string, history = FIRST) {
  const asked: string[] = [];
  server.use(
    sse(`${window.location.origin}/api/v1/stream`, ({ client }) => {
      client.send({ retry: 10_000 });
    }),
    http.untyped.get("/api/v1/*", ({ request }) => {
      const { pathname, searchParams } = new URL(request.url);
      if (pathname.endsWith("/chat-history")) {
        const q = searchParams.get("q") ?? "";
        asked.push(q);
        if (q) return HttpResponse.json({ chats: q === "flaky" ? [FOUND] : [], more: false });
        if (searchParams.get("after") === `run-${TWO}`)
          return HttpResponse.json({ chats: NEXT, more: false });
        return HttpResponse.json({ chats: history, more: history.length > 0 });
      }
      if (pathname.endsWith("/chats")) return HttpResponse.json([]);
      if (pathname === "/api/v1/auth/session")
        return HttpResponse.json({ auth_class: "user", name: "Ada" });
      if (pathname === "/api/v1/projects/demo") return HttpResponse.json(PROJECT);
      if (pathname === "/api/v1/projects") return HttpResponse.json([PROJECT]);
      return new HttpResponse(null, { status: 404 });
    }),
  );
  const router = createRouter({
    routeTree,
    history: createMemoryHistory({ initialEntries: [path] }),
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return { router, asked };
}

const PROJECT = {
  id: 1,
  name: "demo",
  home_repo: "o/r",
  repositories: [],
  status: "active",
  access: "write",
};

const rows = () => within(screen.getByRole("list", { name: "Chats" })).getAllByRole("button");
const first = () => rows()[0] ?? document.body;
const search = () => screen.getByRole("searchbox", { name: "Search the chats that ended" });

test.each([
  {
    where: "a project",
    path: "/projects/demo/chats",
    opened: { pathname: `/projects/demo/chats/${encodeURIComponent(TWO)}`, search: {} },
  },
  {
    where: "Home",
    path: "/chats",
    opened: { pathname: "/chats", search: { project: "demo", key: TWO } },
  },
])(
  "History in $where shows how each chat ended, loads more, searches in the address and opens one beside it",
  async ({ path, opened }) => {
    const { router, asked } = openApp(path);
    fireEvent.click(await screen.findByRole("button", { name: "History" }));

    fireEvent.click(await screen.findByRole("button", { name: "Load more" }));
    expect(await screen.findByText("PR merged")).toBeInTheDocument();
    expect(rows()).toHaveLength(3);
    expect(first()).toHaveTextContent("Planned 3 tasks");
    expect(rows()[1]).toHaveTextContent("Updated 1 task");
    expect(router.state.location.pathname).toBe(path); // it opens none by itself

    fireEvent.change(search(), { target: { value: "fla" } });
    fireEvent.change(search(), { target: { value: "flaky" } });
    expect(await screen.findByText("…retry the flaky checks…")).toBeInTheDocument();
    expect(asked).not.toContain("fla"); // asked once typing stopped
    expect(router.state.location.search).toEqual({ filter: "history", q: "flaky" });

    fireEvent.click(first());
    await expect.poll(() => router.state.location.pathname).toBe(opened.pathname);
    expect(router.state.location.search).toEqual({
      filter: "history",
      q: "flaky",
      ...opened.search,
    });
    // still listed, beside it
    expect(await screen.findByRole("button", { current: true })).toHaveTextContent(FOUND.title);
  },
);

test("a search that finds nothing is cleared in place", async () => {
  const { router } = openApp("/projects/demo/chats?filter=history&q=12");
  expect(await screen.findByText("No chat matches.")).toBeInTheDocument();
  expect(search()).toHaveValue("12");

  fireEvent.click(screen.getByRole("button", { name: "Clear filters" }));

  expect(await screen.findByText("Planned 3 tasks")).toBeInTheDocument();
  expect(router.state.location.search).toEqual({ filter: "history" });
});

test("a history with no chat says so", async () => {
  openApp("/chats?filter=history", []);
  expect(await screen.findByText("No chats have ended yet.")).toBeInTheDocument();
});

test("on a narrow window, History is alone on its page with no chat open", async () => {
  stubMedia(NARROW_QUERY);
  openApp("/chats?filter=history");
  expect(await screen.findByText("Planned 3 tasks")).toBeInTheDocument();
  expect(screen.queryByText("Sit down for a chat")).not.toBeInTheDocument();
});
