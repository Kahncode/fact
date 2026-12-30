import { fireEvent, screen, within } from "@testing-library/react";
import { http as raw, HttpResponse, sse } from "msw";
import { useState } from "react";
import { expect, test, vi } from "vitest";

import { ChatsView, type OpenedChat } from "@/components/chats/chats-view";
import type { Chat } from "@/components/chats/model";
import type { ChatsSearch } from "@/lib/chats-search";
import { useLiveUpdates } from "@/lib/live-updates";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// the stream's hints refetch at the end of a window: a short one here, their real lengths are `live-updates.refetch.test.tsx`'s
vi.mock("@/lib/refresh-times", async (original) => ({
  ...(await original<object>()),
  WINDOW_MS: { chat: 20, open: 20, count: 20, list: 20, insights: 20 },
}));

function chat(key: string, over: Partial<Chat> = {}): Chat {
  return {
    key,
    title: `Chat ${key}`,
    project: "demo",
    workflow: "plan",
    state: "your_turn",
    run_id: `run-${key}`,
    last_message: `Last of ${key}`,
    last_author_type: "agent",
    last_at: "2026-12-01T09:00:00Z",
    unread: false,
    ...over,
  };
}

// The page as its route holds it: the filter and the opened chat in its state, the stream following the project.
function Harness({ project, live = false }: { project?: string; live?: boolean }) {
  const [search, setSearch] = useState<ChatsSearch>({});
  const [opened, setOpened] = useState<OpenedChat | undefined>(undefined);
  useLiveUpdates(live ? ["home"] : []);
  return (
    <ChatsView
      project={project}
      opened={opened}
      search={search}
      onSearch={setSearch}
      onOpen={(next) => {
        setOpened({ project: next.project, key: next.key });
      }}
    />
  );
}

function rowTitles(): string[] {
  const list = screen.getByRole("list", { name: "Chats" });
  return within(list)
    .getAllByRole("button")
    .map((row) => row.querySelector("span span")?.textContent ?? "");
}

test("a new message in a chat moves it to the top once its step hint arrives", async () => {
  let chats = [
    chat("fact:demo/plan-1", { last_at: "2026-12-01T10:00:00Z" }),
    chat("fact:demo/plan-2", { last_at: "2026-12-01T09:00:00Z", state: "answering" }),
  ];
  let send: ((change: object) => void) | undefined;
  server.use(
    http.get("/api/v1/projects/{project}/chats", ({ response }) => response(200).json(chats)),
    http.get("/api/v1/projects", ({ response }) => response(200).json([])),
    sse(`${window.location.origin}/api/v1/stream`, ({ client }) => {
      send = (change) => {
        client.send({ data: JSON.stringify(change) });
      };
    }),
  );
  renderWithRouter(<Harness project="demo" live />);
  await screen.findByRole("list", { name: "Chats" });
  expect(rowTitles()).toEqual(["Chat fact:demo/plan-1", "Chat fact:demo/plan-2"]);
  await expect.poll(() => send !== undefined).toBe(true);

  chats = [
    chat("fact:demo/plan-1", { last_at: "2026-12-01T10:00:00Z" }),
    chat("fact:demo/plan-2", {
      last_at: "2026-12-01T11:00:00Z",
      last_message: "Here is the spec",
      unread: true,
    }),
  ];
  send?.({ type: "step", id: "s1", project: "demo", run: "run-fact:demo/plan-2" });

  await expect.poll(() => rowTitles()).toEqual(["Chat fact:demo/plan-2", "Chat fact:demo/plan-1"]);
  expect(screen.getByText("Here is the spec")).toBeInTheDocument();
});

test("Your turn shows only the chats waiting on the person, its count beside it", async () => {
  server.use(
    http.get("/api/v1/projects/{project}/chats", ({ response }) =>
      response(200).json([
        chat("fact:demo/plan-1"),
        chat("fact:demo/plan-2", { state: "answering" }),
        chat("fact:demo/plan-3", { state: "draft" }),
      ]),
    ),
  );
  renderWithRouter(<Harness project="demo" />);
  const yourTurn = await screen.findByRole("button", { name: "Your turn 1" });
  expect(screen.getByRole("button", { name: "All 3" })).toBeInTheDocument();

  fireEvent.click(yourTurn);
  expect(rowTitles()).toEqual(["Chat fact:demo/plan-1"]);
});

test("opening an unread chat marks it read", async () => {
  const read: string[] = [];
  server.use(
    http.get("/api/v1/projects/{project}/chats", ({ response }) =>
      response(200).json([chat("gh:o/r#4", { unread: true, state: "draft" })]),
    ),
    http.post("/api/v1/runs/{run_id}/chat/read", ({ params, response }) => {
      read.push(params.run_id);
      return response(204).empty();
    }),
    // the opened chat's own reads: not this test's
    raw.get("/api/v1/*", () => HttpResponse.json({ detail: "not here" }, { status: 404 })),
  );
  renderWithRouter(<Harness project="demo" />);
  fireEvent.click(await screen.findByRole("button", { name: /Chat gh:o\/r#4/ }));
  await expect.poll(() => read).toEqual(["run-gh:o/r#4"]);
});

test.each([
  { access: "write", marked: ["run-gh:o/r#5"] },
  { access: "read", marked: [] },
])(
  "on Home an opened chat takes its project's access: $access marks it read $marked",
  async ({ access, marked }) => {
    const read: string[] = [];
    let projectsServed = false;
    server.use(
      http.get("/api/v1/chats", ({ response }) =>
        response(200).json([chat("gh:o/r#5", { project: "other", unread: true, state: "draft" })]),
      ),
      raw.get("/api/v1/projects", () => {
        projectsServed = true;
        return HttpResponse.json([{ id: 7, name: "other", access }]);
      }),
      http.post("/api/v1/runs/{run_id}/chat/read", ({ params, response }) => {
        read.push(params.run_id);
        return response(204).empty();
      }),
      // the opened chat's own reads: not this test's
      raw.get("/api/v1/*", () => HttpResponse.json({ detail: "not here" }, { status: 404 })),
    );
    renderWithRouter(<Harness />);
    fireEvent.click(await screen.findByRole("button", { name: /Chat gh:o\/r#5/ }));
    await expect.poll(() => projectsServed).toBe(true);
    // the read mark fires as soon as the access is known: give it the time it takes for a write access
    await new Promise((resolve) => setTimeout(resolve, 100));
    expect(read).toEqual(marked);
  },
);
