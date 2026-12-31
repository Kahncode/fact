import { fireEvent, screen } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { TaskChatButton } from "@/components/tasks/task-chat-button";
import { PlanningChat } from "@/routes/plan";
import { RUN, SENT, SESSION, STARTED, TASK } from "@/routes/plan.fixtures";
import { noRequests } from "@/test/chat-requests";
import { openMore } from "@/test/more-actions";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// A chat a button just started (docs/spec/planning-sessions.md, Starting): the message sent shows at once, and until the
// agent's first reply the person can add to it.

const ISSUE = "gh:acme/app#3";
const STARTING: Schemas["SessionStatus"] = {
  ...SESSION,
  state: "thinking",
  phase: "preparing_workspace",
  output: null,
  turns: 0,
  reply: "",
  joins_turn: true,
};

/** The issue's chat: no run until Plan starts one, whose workspace gets ready; the messages sent to it. */
function serveStarting() {
  const state: { phase: Schemas["SessionPhase"] } = { phase: "preparing_workspace" };
  const sent: string[] = [];
  const run: Schemas["RunDetail"] = { ...RUN, id: STARTED.run_id, task_key: ISSUE, steps: [] };
  server.use(
    http.get("/api/v1/projects/{project}/tasks/{key}", ({ response }) =>
      response(200).json({ ...TASK, key: ISSUE, state: "idea", runs: [] }),
    ),
    http.get("/api/v1/projects/{project}/chat-choices", ({ response }) =>
      response(200).json({ started: false }),
    ),
    http.post("/api/v1/projects/{project}/tasks/{key}/plan", ({ response }) =>
      response(201).json({ key: ISSUE, run: STARTED }),
    ),
    http.get("/api/v1/runs/{run_id}", ({ response }) => response(200).json(run)),
    http.get("/api/v1/runs/{run_id}/session", ({ response }) =>
      response(200).json({ ...STARTING, phase: state.phase }),
    ),
    noRequests,
    http.get("/api/v1/runs/{run_id}/conversation", ({ response }) => response(200).json([])),
    http.post("/api/v1/runs/{run_id}/session/messages", async ({ request, response }) => {
      sent.push((await request.json()).text);
      return response(200).json(SENT);
    }),
  );
  return { state, sent };
}

function Page() {
  return (
    <>
      <TaskChatButton project="acme" taskKey={ISSUE} label="Plan" />
      <PlanningChat project="acme" taskKey={ISSUE} />
    </>
  );
}

test("a chat Plan started shows its message at once, and takes what the person adds while it gets ready", async () => {
  const { state, sent } = serveStarting();
  const { client } = renderWithRouter(<Page />);

  fireEvent.click(await screen.findByRole("button", { name: "Plan" }));

  expect(await screen.findByText("Getting ready…")).toBeInTheDocument();
  expect(screen.getByRole("region", { name: "Conversation" })).toHaveTextContent("Plan this task.");
  expect(screen.getByRole("status")).toHaveTextContent("Answering");
  const field = screen.getByRole("textbox", { name: "Message" });
  expect(field).toHaveFocus();
  expect(field).toHaveAttribute("placeholder", "Add anything it should know…");
  expect(screen.getByRole("button", { name: "Send" })).toBeDisabled();
  expect((await openMore()).getByRole("button", { name: "Pause" })).toBeDisabled();
  fireEvent.click(screen.getByRole("button", { name: "More actions" }));

  for (const text of ["Keep it small.", "No new dependency."]) {
    fireEvent.change(field, { target: { value: text } });
    const send = screen.getByRole("button", { name: "Send" });
    await expect.poll(() => send).toBeEnabled();
    fireEvent.click(send);
    await expect.poll(() => sent.at(-1)).toBe(text);
  }

  expect(sent).toEqual(["Keep it small.", "No new dependency."]);
  // in the order they were written, above the turn that takes them all
  await expect
    .poll(() => screen.getByRole("region", { name: "Conversation" }).textContent)
    .toMatch(/Plan this task\..*Keep it small\..*No new dependency\..*Getting ready/s);

  state.phase = "answering";
  await client.invalidateQueries({ queryKey: ["runs"] });
  expect(await screen.findByText("Thinking…")).toBeInTheDocument();
});
