import { fireEvent, screen } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { GateChatButton } from "@/components/needs-you/gate-chat-button";
import { ExperimentsView } from "@/components/improve/experiments-view";
import { ScorersView } from "@/components/improve/scorers-view";
import { TaskChatButton } from "@/components/tasks/task-chat-button";
import { NARROW_QUERY } from "@/lib/narrow";
import { RUN, STARTED, TASK } from "@/routes/plan.fixtures";
import { chatOver } from "@/test/chat-over";
import { servePlanStart, serveSessionStart } from "@/test/chat-start";
import { stubMedia } from "@/test/media";
import { asSignedIn } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// Every button starts its chat with the click, once, and opens the one already open instead, but a change of `.fact/`
// (docs/spec/planning-sessions.md, Starting).

const ISSUE = "gh:acme/app#3";
const GATE_KEY = "fact:acme/gate-r1.needs_human-1";
const GATE_CHAT: Schemas["GateChat"] = {
  key: GATE_KEY,
  project: "acme",
  run_id: null,
  running: false,
  gate_run_id: "r1",
  gate_project: "acme",
  gate_id: "needs_human-1",
  gate_open: true,
  task_key: "gh:acme/home#7",
  holds_plan: false,
  question: "Ship it?",
  human_need: "instruction",
};

function serveTask(fields: Partial<Schemas["TaskDetail"]>) {
  server.use(
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) =>
      response(200).json({ ...TASK, key: ISSUE, state: "idea", runs: [], ...fields }),
    ),
  );
}

function serveGate(chat: Partial<Schemas["GateChat"]>, outputs: Schemas["OutputOut"][] = []) {
  server.use(
    http.get("/api/v1/runs/{run_id}/gates/{gate_id}/chat", ({ response }) =>
      response(200).json({ ...GATE_CHAT, ...chat }),
    ),
    http.get("/api/v1/runs/{run_id}", ({ response }) =>
      response(200).json({ ...RUN, id: "c1", status: "finished", outcome: "stopped", outputs }),
    ),
  );
  return servePlanStart();
}

const chatPath = (key: string) => `/projects/acme/chats/${encodeURIComponent(key)}`;
const gateButton = (typed?: string) => (
  <GateChatButton
    project="acme"
    gate={{ runId: "r1", gateId: "needs_human-1", question: "Ship it?" }}
    typed={typed}
  />
);

test("a double click starts one chat", async () => {
  serveTask({});
  const sent = servePlanStart();
  renderWithRouter(<TaskChatButton project="acme" taskKey={ISSUE} label="Plan" />);

  const plan = await screen.findByRole("button", { name: "Plan" });
  fireEvent.click(plan);
  fireEvent.click(plan);

  await expect.poll(chatOver).toBe(chatPath(ISSUE));
  expect(sent).toEqual(["Plan this task."]);
});

test("a task whose chat started meanwhile is opened, nothing sent", async () => {
  serveTask({ runs: [{ ...RUN, task_key: ISSUE }] });
  const sent = servePlanStart();
  renderWithRouter(<TaskChatButton project="acme" taskKey={ISSUE} label="Plan" />);

  fireEvent.click(await screen.findByRole("button", { name: "Plan" }));

  await expect.poll(chatOver).toBe(chatPath(ISSUE));
  expect(sent).toEqual([]);
});

test("Chat on a task neither held nor to plan opens its page and sends nothing", async () => {
  serveTask({ state: "ready" });
  const sent = servePlanStart();
  renderWithRouter(<TaskChatButton project="acme" taskKey={ISSUE} label="Chat" />);

  fireEvent.click(await screen.findByRole("button", { name: "Chat" }));

  await expect.poll(chatOver).toBe(chatPath(ISSUE));
  expect(sent).toEqual([]);
});

test.each([
  ["going", { run_id: "c1", running: true }],
  ["a draft", { run_id: "c1" }],
])("Chat on a gate whose chat is %s opens it and sends nothing", async (_state, chat) => {
  const sent = serveGate(chat);
  renderWithRouter(gateButton("The first one"));

  fireEvent.click(await screen.findByRole("button", { name: "Chat" }));

  await expect.poll(chatOver).toBe(chatPath(GATE_KEY));
  expect(sent).toEqual([]);
});

test("on a narrow window a gate's Chat opens the chat full screen", async () => {
  stubMedia(NARROW_QUERY);
  serveGate({ run_id: "c1", running: true });
  const { router } = renderWithRouter(gateButton());

  fireEvent.click(await screen.findByRole("button", { name: "Chat" }));

  await expect.poll(() => router.state.location.pathname).toBe(chatPath(GATE_KEY));
});

test("Chat on a gate with no chat sends the first message to the gate's chat task", async () => {
  serveGate({});
  const to: string[] = [];
  server.use(
    http.post(
      "/api/v1/projects/{project}/tasks/{key}/plan",
      async ({ params, request, response }) => {
        to.push(decodeURIComponent(params.key), (await request.json())?.message ?? "");
        return response(201).json({ key: GATE_KEY, run: STARTED });
      },
    ),
  );
  renderWithRouter(gateButton());

  fireEvent.click(await screen.findByRole("button", { name: "Chat" }));

  await expect.poll(chatOver).toBe(chatPath(GATE_KEY));
  expect(to).toEqual([GATE_KEY, "Help me answer this."]);
});

test("Chat on a gate whose chat was discarded starts it again, with what the card's field holds", async () => {
  const discarded = { key: "proposal", output_type: "proposal", state: "discarded", data: {} };
  const sent = serveGate({ run_id: "c1" }, [discarded as Schemas["OutputOut"]]);
  renderWithRouter(gateButton(" The first one? "));

  fireEvent.click(await screen.findByRole("button", { name: "Chat" }));

  await expect.poll(() => sent).toEqual(["The first one?"]);
});

test("a start the API refuses says why on the card, and the button works again", async () => {
  serveGate({});
  server.use(
    http.untyped.post(
      "/api/v1/projects/:project/tasks/:key/plan",
      () => new Response(JSON.stringify({ detail: "The gate is closed" }), { status: 409 }),
    ),
  );
  renderWithRouter(gateButton());

  fireEvent.click(await screen.findByRole("button", { name: "Chat" }));

  expect(await screen.findByRole("alert")).toHaveTextContent("The gate is closed");
  expect(screen.getByRole("button", { name: "Chat" })).toBeEnabled();
});

const NEW_KEY = "fact:acme/plan-7";
const IMPROVE = [
  ["New experiment", <ExperimentsView project="acme" />, "Help me set up an experiment."],
  ["New scorer", <ScorersView project="acme" />, "Help me write a scorer."],
] as const;

test.each(IMPROVE)(
  "%s starts a new chat with its default message",
  async (label, view, message) => {
    const sent = serveSessionStart(NEW_KEY);
    renderWithRouter(asSignedIn("write", view));

    fireEvent.click(await screen.findByRole("button", { name: label }));

    await expect.poll(chatOver).toBe(chatPath(NEW_KEY));
    expect(sent).toEqual([message]);
  },
);

test("a button that changes .fact/ starts a new chat while one with the same message is open", async () => {
  const message = "Help me write a scorer.";
  const sent = serveSessionStart(NEW_KEY);
  const open = { ...RUN, status: "running" as const };
  server.use(
    http.get("/api/v1/projects/{project}/chats", ({ response }) =>
      response(200).json([
        {
          key: "fact:acme/plan-6",
          title: message,
          project: "acme",
          workflow: "plan",
          state: "your_turn",
          run_id: open.id,
          last_message: "",
          last_author_type: "agent",
          last_at: "2026-12-01T00:00:00Z",
          unread: false,
        },
      ]),
    ),
  );
  serveTask({ key: "fact:acme/plan-6", body: message, runs: [open] });
  renderWithRouter(asSignedIn("write", <ScorersView project="acme" />));

  fireEvent.click(await screen.findByRole("button", { name: "New scorer" }));

  await expect.poll(chatOver).toBe(chatPath(NEW_KEY));
  expect(sent).toEqual([message]);
});
