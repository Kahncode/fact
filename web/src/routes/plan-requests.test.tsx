import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { PlanningChat } from "@/routes/plan";
import { KEY, QUESTIONS, RUN, SESSION, serve, STARTED, TASK } from "@/routes/plan.fixtures";
import { openMore } from "@/test/more-actions";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// What a chat's agent asks to do in fact shows on the composer before any question, and what was answered or done is a
// row of the conversation (docs/spec/chat-access.md, How it asks; docs/spec/ui-chats.md, A request to act).

type ChatRequest = Schemas["ChatRequestOut"];

const STOP: ChatRequest = {
  id: "q1",
  run_id: "r1",
  at: "2026-11-29T08:02:00Z",
  level: "consequences",
  state: "open",
  allowed_by: null,
  ask: "Stop the run of {}",
  done: "Stopped the run of {}",
  object: { text: "#228", url: "/projects/acme/runs/r9" },
  detail: "Implement is running, 24 min in.",
  person: "ada",
  mine: true,
};
const LABELS: ChatRequest = {
  ...STOP,
  id: "q2",
  level: "easy",
  ask: "Change the labels of {}",
  object: { text: "#250", url: null },
  detail: "",
};

/** The chat's requests, which an answer closes and the switch changes; what the page sent. */
function serveRequests(first: Partial<Schemas["ChatRequests"]>) {
  const sent: unknown[] = [];
  const held: Schemas["ChatRequests"] = { allow_all: false, asks: [], acts: [], ...first };
  server.use(
    http.get("/api/v1/runs/{run_id}/chat/requests", ({ response }) => response(200).json(held)),
    http.post(
      "/api/v1/runs/{run_id}/chat/requests/{request_id}",
      async ({ params, request, response }) => {
        const { allow } = await request.json();
        sent.push([params.request_id, allow]);
        held.asks = held.asks.filter((each) => each.id !== params.request_id);
        return response(200).json({ ...STOP, state: allow ? "allowed" : "denied" });
      },
    ),
    http.put("/api/v1/runs/{run_id}/chat/allow-all", async ({ request, response }) => {
      const { on } = await request.json();
      sent.push(on);
      held.allow_all = on;
      return response(200).json({ on });
    }),
  );
  return sent;
}

const open = () => renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);
const request = () => screen.findByRole("group", { name: "The agent asks to act" });

test("requests are answered one at a time, the oldest first, and before the agent's question", async () => {
  serve({ ...SESSION, questions: QUESTIONS });
  const sent = serveRequests({ asks: [STOP, LABELS] });
  open();

  const card = within(await request());
  expect(card.getByText("Stop the run of", { exact: false })).toHaveTextContent(
    "Stop the run of #228?",
  );
  expect(card.getByRole("link", { name: "#228" })).toHaveAttribute(
    "href",
    "/projects/acme/runs/r9",
  );
  expect(card.getByText("1 of 2")).toBeInTheDocument();
  expect(screen.queryByRole("group", { name: "The agent asks" })).toBeNull();
  fireEvent.click(card.getByRole("button", { name: "Deny" }));

  fireEvent.click(await screen.findByRole("button", { name: "Allow in this chat" }));
  expect(await screen.findByRole("group", { name: "The agent asks" })).toBeInTheDocument();
  expect(screen.queryByRole("group", { name: "The agent asks to act" })).toBeNull();
  expect(sent).toEqual([
    ["q1", false],
    ["q2", true],
  ]);
});

test("a message can be sent while a request waits, and answers no question", async () => {
  const { sent, answered } = serve({ ...SESSION, questions: QUESTIONS });
  serveRequests({ asks: [STOP] });
  open();

  await request();
  fireEvent.change(screen.getByRole("textbox", { name: "Message" }), {
    target: { value: "Wait for its checks" },
  });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  await waitFor(() => {
    expect(sent).toEqual(["Wait for its checks"]);
  });
  expect(answered).toEqual([]);
});

test("another member reads whom the chat waits for, and cannot answer", async () => {
  serve();
  serveRequests({ asks: [{ ...STOP, person: "grace", mine: false }] });
  open();

  const card = within(await request());
  expect(card.getByText("This chat waits for grace")).toBeInTheDocument();
  expect(card.queryByRole("button")).toBeNull();
});

test("a draft's request is the person's turn, and allowing it opens the run it starts", async () => {
  const draft = { ...RUN, status: "finished", outcome: "stopped" } as const;
  serve(SESSION, draft);
  const sent = serveRequests({ asks: [STOP] });
  server.use(
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) =>
      response(200).json({
        ...TASK,
        runs: sent.length > 0 ? [{ ...RUN, id: STARTED.run_id }, draft] : [draft],
      }),
    ),
    http.get("/api/v1/runs/{run_id}", ({ params, response }) =>
      response(200).json(params.run_id === "r1" ? draft : { ...RUN, id: params.run_id }),
    ),
  );
  open();

  const card = within(await request());
  expect(await screen.findByText("Your turn")).toBeInTheDocument();
  fireEvent.click(card.getByRole("button", { name: "Allow" }));
  // Pause is a going run's alone
  await waitFor(async () => {
    const more = await openMore();
    expect(more.getByRole("button", { name: "Pause" })).toBeInTheDocument();
  });
});

test("Allow all actions is turned on in the menu and off under the bar", async () => {
  serve();
  const sent = serveRequests({});
  open();

  const more = await openMore();
  fireEvent.click(await more.findByRole("switch", { name: "Allow all actions" }));
  expect(await screen.findByText("Allow all actions is on in this chat")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "Turn off" }));
  await waitFor(() => {
    expect(screen.queryByText("Allow all actions is on in this chat")).toBeNull();
  });
  expect(sent).toEqual([true, false]);
});

test("what was done, allowed or denied stays in the conversation, by whom", async () => {
  serve();
  const act = (id: string, over: Partial<ChatRequest>): ChatRequest => ({ ...STOP, id, ...over });
  serveRequests({
    acts: [
      act("a1", { state: "done", allowed_by: "allow_all" }),
      act("a2", { state: "done", allowed_by: "chat" }),
      act("a3", { state: "denied", mine: false, person: "grace" }),
      act("a4", { state: "allowed", allowed_by: "once" }),
      act("a5", { state: "failed", allowed_by: "once" }),
    ],
  });
  open();

  const conversation = await screen.findByRole("region", { name: "Conversation" });
  await within(conversation).findAllByRole("link", { name: "#228" });
  const rows = within(conversation)
    .getAllByRole("listitem")
    .map((row) => row.textContent)
    .filter((text) => text.includes("#228"));
  expect(rows).toEqual([
    "Stopped the run of #228 · allowed by Allow all actions",
    "Stopped the run of #228 · allowed by you",
    "Stop the run of #228 · denied by grace",
    "Stop the run of #228 · allowed by you",
    "Stop the run of #228 · allowed by you, but it failed",
  ]);
});
