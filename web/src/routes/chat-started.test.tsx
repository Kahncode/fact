import { useLocation } from "@tanstack/react-router";
import { fireEvent, screen, within } from "@testing-library/react";
import { HttpResponse } from "msw";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { OpenChat } from "@/components/chats/open-chat";
import { PlanRedBranch } from "@/components/home/plan-red-branch";
import { CHAT, KEY as RESULTS_KEY, said } from "@/components/results-chat/results-chat.fixtures";
import { ResultsChatButton } from "@/components/results-chat/results-chat-button";
import { RUN, SESSION, STARTED, TASK } from "@/routes/plan.fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// A chat just started (docs/spec/ui-chats.md, What a person always knows): from Send, or from the button that sent its
// first message, the message stays on screen, never a loader, while the chat's page reads the rest.

const CHATS = "/projects/acme/chats/";
/** Where a button starts a chat in the page itself: over any other page it opens the popup. */
const LIST = "/projects/acme/chats";
const KEY = "fact:acme/plan-7";
const EDIT_KEY = "fact:acme/edit-1";
const MESSAGE = "Add an export";

/** An answer held back until the test lets it go. */
function held() {
  let release: () => void = () => undefined;
  const until = new Promise<void>((resolve) => {
    release = resolve;
  });
  return { until, release };
}

/** The new run, its agent getting ready, the conversation holding `messages`. */
function serveRun(messages: Schemas["MessageOut"][] = []) {
  server.use(
    http.get("/api/v1/runs/{run_id}", ({ response }) =>
      response(200).json({ ...RUN, id: STARTED.run_id, steps: [] }),
    ),
    http.get("/api/v1/runs/{run_id}/session", ({ response }) =>
      response(200).json({
        ...SESSION,
        state: "thinking",
        phase: "preparing_workspace",
        output: null,
        turns: 0,
        reply: "",
        joins_turn: true,
      }),
    ),
    http.get("/api/v1/runs/{run_id}/conversation", ({ response }) => response(200).json(messages)),
  );
}

/** The chat of the address's key, as Chats opens it; `button` where the address has none. */
function Page({ button }: { button?: React.ReactNode }) {
  const { pathname } = useLocation();
  if (!pathname.startsWith(CHATS)) return button;
  const key = decodeURIComponent(pathname.slice(CHATS.length));
  return <OpenChat project="acme" chatKey={key} showProject={false} />;
}

const conversation = () => screen.getByRole("region", { name: "Conversation" });
const times = (message: string) => conversation().textContent.split(message).length - 1;

/** The message once, and no page loader. */
function expectShown(message: string) {
  expect(times(message)).toBe(1);
  expect(screen.queryByText(/^Loading/)).toBeNull();
}

/** Type in the composer before the chat is read, let it be read, and find the field as it was. */
async function expectKept(read: () => void, arrived: () => Promise<unknown>) {
  const field = screen.getByRole("textbox", { name: "Message" });
  await expect.poll(() => field).toHaveFocus();
  fireEvent.change(field, { target: { value: "And keep it small" } });
  read();
  await arrived();
  expect(screen.getByRole("textbox", { name: "Message" })).toBe(field);
  expect(field).toHaveValue("And keep it small");
  expect(field).toHaveFocus();
}

test("a new chat's first message stays on screen from Send until its task is read", async () => {
  const start = held();
  const task = held();
  serveRun();
  server.use(
    http.get("/api/v1/projects/{project}/chat-choices", ({ response }) =>
      response(200).json({ started: false }),
    ),
    http.post("/api/v1/projects/{project}/chat/prepare", ({ response }) =>
      response(200).json({ prepared: false }),
    ),
    http.post("/api/v1/projects/{project}/planning-sessions", async ({ response }) => {
      await start.until;
      return response(201).json({ key: KEY, run: STARTED });
    }),
    http.get("/api/v1/projects/{project}/tasks/{key}", async ({ response }) => {
      await task.until;
      return response(200).json({
        ...TASK,
        key: KEY,
        title: "The title as read",
        body: MESSAGE,
        runs: [{ ...RUN, id: STARTED.run_id }],
      });
    }),
  );
  const { router } = renderWithRouter(<Page />, `${CHATS}new`);

  fireEvent.change(await screen.findByRole("textbox", { name: "Message" }), {
    target: { value: MESSAGE },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  await expect.poll(() => conversation().textContent).toContain(MESSAGE);
  expectShown(MESSAGE);
  start.release();

  await expect.poll(() => router.state.location.pathname).toBe(CHATS + encodeURIComponent(KEY));
  expect(await screen.findByRole("heading", { name: MESSAGE })).toBeInTheDocument();
  await screen.findByText("Getting ready…");
  expectShown(MESSAGE);
  await expectKept(task.release, () => screen.findByRole("heading", { name: "The title as read" }));
  expectShown(MESSAGE);
});

test.each([
  { text: MESSAGE, title: MESSAGE },
  { text: "", title: "items.csv" },
])("a new chat's first message with a file shows once, titled $title", async ({ text, title }) => {
  serveRun();
  server.use(
    http.get("/api/v1/projects/{project}/chat-choices", ({ response }) =>
      response(200).json({ started: false }),
    ),
    http.post("/api/v1/projects/{project}/chat/prepare", ({ response }) =>
      response(200).json({ prepared: false }),
    ),
    http.untyped.post("/api/v1/projects/acme/chat/files", () =>
      HttpResponse.json(
        { id: "f1", name: "items.csv", media_type: "text/csv", size: 3 },
        { status: 201 },
      ),
    ),
    http.post("/api/v1/projects/{project}/planning-sessions", ({ response }) =>
      response(201).json({ key: KEY, run: STARTED }),
    ),
    http.get("/api/v1/projects/{project}/tasks/{key}", () => new Promise<never>(() => undefined)),
  );
  renderWithRouter(<Page />, `${CHATS}new`);

  const field = await screen.findByRole("textbox", { name: "Message" });
  fireEvent.change(field, { target: { value: text } });
  fireEvent.paste(field, {
    clipboardData: { types: ["Files"], files: [new File(["a,b"], "items.csv")], getData: () => "" },
  });
  await expect.poll(() => screen.getByRole("button", { name: "Send" })).toBeEnabled();
  fireEvent.click(screen.getByRole("button", { name: "Send" }));

  expect(await screen.findByRole("heading", { name: title })).toBeInTheDocument();
  await screen.findByText("Getting ready…");
  expectShown("items.csv");
  if (text) expectShown(text);
});

test("the red default branch's Plan shows the message it sent at once", async () => {
  serveRun();
  server.use(
    http.get("/api/v1/projects/{project}/chats", ({ response }) => response(200).json([])),
    http.post("/api/v1/projects/{project}/planning-sessions", ({ response }) =>
      response(201).json({ key: KEY, run: STARTED }),
    ),
    http.get("/api/v1/projects/{project}/tasks/{key}", () => new Promise<never>(() => undefined)),
  );
  renderWithRouter(
    <Page button={<PlanRedBranch project="acme" title="Red" detail="lint" />} />,
    LIST,
  );

  fireEvent.click(await screen.findByRole("button", { name: "Plan" }));

  await screen.findByText("Getting ready…");
  expect(within(conversation()).getByText(/lint/)).toBeInTheDocument();
  expect(screen.queryByText(/^Loading/)).toBeNull();
});

test("a just-started AI edit shows its message until the edit and its task are read", async () => {
  const edit = held();
  const task = held();
  serveRun();
  let started = false;
  server.use(
    http.get("/api/v1/projects/{project}/edit", async ({ request, response }) => {
      const key = new URL(request.url).searchParams.get("key");
      if (key === null && !started) return response(200).json({ state: "none" });
      if (key !== null) await edit.until;
      return response(200).json({ state: "running", key: EDIT_KEY, run_id: STARTED.run_id });
    }),
    http.post("/api/v1/projects/{project}/chat/prepare", ({ response }) =>
      response(200).json({ prepared: false }),
    ),
    http.post("/api/v1/projects/{project}/edit", ({ response }) => {
      started = true;
      return response(201).json({ key: EDIT_KEY, run: STARTED, resumed: false });
    }),
    http.get("/api/v1/projects/{project}/tasks/{key}", async ({ response }) => {
      await task.until;
      return response(200).json({ ...TASK, key: EDIT_KEY, body: MESSAGE, body_author: "grace" });
    }),
  );
  const { router } = renderWithRouter(<Page />, `${CHATS}edit`);

  fireEvent.change(await screen.findByRole("textbox", { name: "Message" }), {
    target: { value: MESSAGE },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  await expect.poll(() => conversation().textContent).toContain(MESSAGE);
  expectShown(MESSAGE);

  await expect
    .poll(() => router.state.location.pathname)
    .toBe(CHATS + encodeURIComponent(EDIT_KEY));
  await screen.findByText("Getting ready…");
  expectShown(MESSAGE);
  await expectKept(
    () => {
      edit.release();
      task.release();
    },
    () => screen.findByText("grace"),
  );
  expectShown(MESSAGE);
});

test("a just-started chat on results shows its message until the chat is read", async () => {
  const chat = held();
  const read = held();
  serveRun([said({ run_id: STARTED.run_id, body: MESSAGE })]);
  server.use(
    http.get("/api/v1/projects/{project}/results-chat", async ({ request, response }) => {
      if (!new URL(request.url).searchParams.has("key"))
        return response(200).json({ ...CHAT, key: null, state: "none", run_id: null });
      await chat.until;
      read.release();
      return response(200).json({ ...CHAT, run_id: STARTED.run_id });
    }),
    http.post("/api/v1/projects/{project}/results-chat", ({ response }) =>
      response(201).json({ key: RESULTS_KEY, run_id: STARTED.run_id, project: "acme" }),
    ),
  );
  const button = (
    <ResultsChatButton
      project="acme"
      about={{ subject: "comparison", name: "12" }}
      message={MESSAGE}
    />
  );
  renderWithRouter(<Page button={button} />, LIST);

  fireEvent.click(await screen.findByRole("button", { name: "Chat" }));

  await screen.findByText("Getting ready…");
  expectShown(MESSAGE);
  await expectKept(chat.release, () => screen.findByRole("heading", { name: CHAT.title }));
  await read.until;
  expectShown(MESSAGE);
});
