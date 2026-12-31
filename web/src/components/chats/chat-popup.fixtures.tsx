import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createMemoryHistory, createRouter, RouterProvider } from "@tanstack/react-router";
import { act, fireEvent, render, screen, within } from "@testing-library/react";
import { HttpResponse, sse } from "msw";
import { expect } from "vitest";

import type { ReadyChat } from "@/api/device-queries";
import type { Schemas } from "@/api/client";
import type { Chat } from "@/components/chats/model";
import { routeTree } from "@/router";
import { KEY, serve, STARTED, TASK } from "@/routes/plan.fixtures";
import { http, server } from "@/test/server";

// fact itself, its own routes in its own shell, for the tests of a chat over a page: the pages behind it have nothing to
// show (the API answers them 404), the chat has all it reads.

const PROJECT: Schemas["ProjectOut"] = {
  id: 1,
  name: "acme",
  home_repo: "acme/app",
  repositories: [],
  status: "active",
  paused: false,
  quiet: false,
  visibility: "private",
  access: "write",
  open_runs: 0,
  first_sync_requested: false,
};

/** Another project the person may write. */
const OTHER: Schemas["ProjectOut"] = { ...PROJECT, id: 2, name: "beta", home_repo: "acme/beta" };

export const RUN_PAGE = "/projects/acme/runs/r9";
export const TASK_PAGE = `/projects/acme/tasks/${encodeURIComponent("gh:acme/app#3")}`;
export const LIST_PAGE = "/projects/acme/insights";
export const OTHER_RUN_PAGE = "/projects/beta/runs/r9";
export const OTHER_LIST_PAGE = "/projects/beta/insights";
export const CHATS_PAGE = "/projects/acme/chats";

/** The chat `KEY` of `routes/plan.fixtures`, as the list has it. */
export const LISTED: Chat = {
  key: KEY,
  title: "Export items as CSV",
  project: "acme",
  workflow: "plan",
  state: "your_turn",
  run_id: "r1",
  last_message: "Archived items too",
  last_author_type: "agent",
  last_at: "2026-11-29T08:01:00Z",
  unread: false,
};

const NAMES: Partial<Record<Schemas["AboutSubject"], string>> = {
  run: "the failed run of #3",
  task: "#3 Export items",
};

/** Serve the shell and the chats `state` lists; the first messages sent, and what this tab said it has in view. */
export function serveFact(state: { chats?: Chat[]; ready?: ReadyChat[] } = {}) {
  const inView: (string | null | undefined)[] = [];
  server.use(
    http.untyped.all("/api/v1/*", () => new HttpResponse(null, { status: 404 })),
    sse(`${window.location.origin}/api/v1/stream`, ({ client }) => {
      client.send({ retry: 10_000 });
    }),
  );
  serve();
  server.use(
    http.get("/api/v1/projects", ({ response }) => response(200).json([PROJECT, OTHER])),
    http.get("/api/v1/projects/{project}", ({ params, response }) =>
      response(200).json(params.project === OTHER.name ? OTHER : PROJECT),
    ),
    http.get("/api/v1/chats", ({ response }) => response(200).json(state.chats ?? [])),
    http.get("/api/v1/projects/{project}/chats", ({ response }) =>
      response(200).json(state.chats ?? []),
    ),
    http.get("/api/v1/account/ready-chats", ({ response }) =>
      response(200).json(state.ready ?? []),
    ),
    http.put("/api/v1/account/views/{view_id}", async ({ request, response }) => {
      inView.push((await request.json()).chat_run_id);
      return response(204).empty();
    }),
  );
  return { started: serveStart(), inView };
}

/** Serve what a new chat reads and starts; the first messages sent. */
function serveStart() {
  const started: Schemas["SessionIn"][] = [];
  server.use(
    http.get("/api/v1/projects/{project}/chat-about", ({ query, response }) => {
      const subject = query.get("subject");
      const name = NAMES[subject] ?? subject;
      return response(200).json({ subject, ref: query.get("ref"), name });
    }),
    http.get("/api/v1/projects/{project}/chat-choices", ({ response }) =>
      response(200).json({ started: false }),
    ),
    http.post("/api/v1/projects/{project}/chat/prepare", ({ response }) =>
      response(200).json({ prepared: false }),
    ),
    http.post("/api/v1/projects/{project}/planning-sessions", async ({ request, response }) => {
      started.push(await request.json());
      return response(201).json({ key: KEY, run: { ...STARTED, run_id: "r1" } });
    }),
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ params, response }) => {
      const about = started[0]?.about ?? null;
      return params.key === KEY
        ? response(200).json({
            ...TASK,
            chat_about: about && { ...about, name: NAMES[about.subject] ?? "" },
          })
        : response(200).json({ ...TASK, key: params.key, id: "3", state: "ready", runs: [] });
    }),
  );
  return started;
}

/** Open fact at `path`, a tab's first page; `unmount` and open it again to reload. */
export function openFact(path: string) {
  const router = createRouter({
    routeTree,
    history: createMemoryHistory({ initialEntries: [path] }),
  });
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const { unmount } = render(
    <QueryClientProvider client={client}>
      <RouterProvider router={router} />
    </QueryClientProvider>,
  );
  return {
    unmount,
    path: () => router.state.location.pathname,
    goTo: (href: string) => act(() => router.navigate({ href })),
  };
}

/** The header's chats icon. */
export const chatsIcon = () => screen.findByRole("button", { name: /^Chats/ });

/** Press it, and find the popup. */
export async function openPopupFromIcon() {
  fireEvent.click(await chatsIcon());
  return screen.findByRole("dialog");
}

/** The open popup, or null: closed, it stays in the page, hidden. */
export const popup = () => screen.queryByRole("dialog");
export const field = () =>
  within(screen.getByRole("dialog")).getByRole("textbox", { name: "Message" });
export const type = (text: string) => fireEvent.change(field(), { target: { value: text } });
export const press = (name: string | RegExp) =>
  fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name }));

/** Press the task page's Chat, off until the person's access to the project is read, which draws the page again. */
export async function pressTaskChat() {
  const chat = () => screen.queryByRole("button", { name: "Chat" });
  await expect.poll(() => chat()?.matches(":enabled")).toBe(true);
  fireEvent.click(screen.getByRole("button", { name: "Chat" }));
}
