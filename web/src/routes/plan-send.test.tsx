import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { HttpResponse } from "msw";
import { expect, test, vi } from "vitest";

import type { Schemas } from "@/api/client";
import { Conversation } from "@/components/plan/conversation";
import { PlanningChat } from "@/routes/plan";
import { KEY, OK, RUN, SENT, SESSION, serve } from "@/routes/plan.fixtures";
import { runDetail } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// The person is never left wondering whether the session heard them: their message shows at once, the live turn says
// what it waits for, if anything, and a message sent while a turn runs waits in the conversation, cancellable.

const THINKING: Schemas["SessionStatus"] = { ...SESSION, state: "thinking" };

test("a sent message shows at once, before the API answers; a refused one is removed and its reason shown", async () => {
  serve();
  let answer: () => void = () => undefined;
  const answered = new Promise<void>((resolve) => {
    answer = resolve;
  });
  server.use(
    http.untyped.post("/api/v1/runs/:runId/session/messages", async () => {
      await answered;
      return HttpResponse.json(
        { detail: "the step is committing: wait for it to finish" },
        { status: 409 },
      );
    }),
  );
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  const composer = await screen.findByRole("textbox", { name: "Message" });
  await waitFor(() => {
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled(); // nothing typed yet
  });
  fireEvent.change(composer, { target: { value: "Split the route" } });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));

  expect(screen.getByLabelText("Sending: Split the route")).toBeInTheDocument();
  expect(screen.getByText("Thinking…")).toBeInTheDocument(); // the turn too
  expect(composer).toHaveValue("");

  answer();
  expect(await screen.findByRole("alert")).toHaveTextContent(
    "the step is committing: wait for it to finish",
  );
  expect(screen.queryByLabelText("Sending: Split the route")).not.toBeInTheDocument();
  expect(screen.queryByText("Thinking…")).not.toBeInTheDocument();
  expect(composer).toHaveValue("Split the route"); // back in the composer, to send again
});

test("the live turn names only a real wait, and never how the agent is started", async () => {
  const run = runDetail({ ...RUN, steps: [] });
  const phases: [Schemas["SessionPhase"], string][] = [
    ["waiting_for_slot", "Waiting for a free runner slot…"],
    ["preparing_workspace", "Preparing the workspace…"],
    ["restoring_session", "Restoring the draft…"],
    ["starting_agent", "Thinking…"],
    ["requesting", "Thinking…"],
    ["answering", "Thinking…"],
    ["checkpointing", "Thinking…"],
  ];
  for (const [phase, words] of phases) {
    const { unmount } = renderWithRouter(
      <Conversation
        project="acme"
        run={run}
        session={{ ...THINKING, phase }}
        messages={[]}
        sending={false}
        onPick={() => undefined}
        onSend={() => undefined}
      />,
    );
    expect(await screen.findByText(words)).toBeInTheDocument();
    unmount();
  }
});

test("a message sent while a turn runs is queued in the conversation, and Cancel drops it", async () => {
  const queued = { text: "And the gadget", author: "Ada", at: "2026-11-29T08:02:00Z" };
  serve({ ...THINKING, phase: "checkpointing", queued });
  const cancelled = vi.fn();
  server.use(
    http.post("/api/v1/runs/{run_id}/session/cancel", ({ response }) => {
      cancelled();
      return response(200).json(OK);
    }),
  );
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  const message = await screen.findByLabelText(/^Queued: And the gadget$/);
  fireEvent.change(screen.getByRole("textbox", { name: "Message" }), {
    target: { value: "Rather the widget" },
  });
  expect(screen.getByRole("button", { name: "Send" })).toBeEnabled(); // a turn runs: it would be queued
  expect(screen.getByRole("button", { name: /Commit plan/ })).toBeDisabled();

  fireEvent.click(within(message).getByRole("button", { name: "Cancel" }));
  await vi.waitFor(() => {
    expect(cancelled).toHaveBeenCalledOnce();
  });
});

test("a message sent while a turn runs, then cancelled, does not come back as sending", async () => {
  serve(THINKING);
  let session: Schemas["SessionStatus"] = THINKING;
  server.use(
    http.get("/api/v1/runs/{run_id}/session", ({ response }) => response(200).json(session)),
    http.post("/api/v1/runs/{run_id}/session/messages", async ({ request, response }) => {
      const { text } = await request.json();
      session = { ...THINKING, queued: { text, author: "Ada", at: "2026-11-29T08:02:00Z" } };
      return response(200).json({ ...SENT, queued: true });
    }),
    http.post("/api/v1/runs/{run_id}/session/cancel", ({ response }) => {
      session = THINKING;
      return response(200).json(OK);
    }),
  );
  renderWithRouter(<PlanningChat project="acme" taskKey={KEY} />);

  const composer = await screen.findByRole("textbox", { name: "Message" });
  await waitFor(() => {
    expect(screen.getByRole("button", { name: "Send" })).toBeDisabled(); // nothing typed yet
  });
  fireEvent.change(composer, { target: { value: "Rather the widget" } });
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  const message = await screen.findByLabelText(/^Queued: Rather the widget$/);
  expect(screen.queryByLabelText("Sending: Rather the widget")).not.toBeInTheDocument();

  fireEvent.click(within(message).getByRole("button", { name: "Cancel" }));
  await waitFor(() => {
    expect(screen.queryByLabelText(/^Queued: /)).not.toBeInTheDocument();
  });
  expect(screen.queryByLabelText("Sending: Rather the widget")).not.toBeInTheDocument();
});
