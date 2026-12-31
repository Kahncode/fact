import { act, fireEvent, screen } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { GateChat } from "@/components/gate-chat/gate-chat";
import { RUN, SESSION, serve } from "@/routes/plan.fixtures";
import { runDetail } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// A gate's chat proposes the gate's answer (docs/spec/ui-chats.md, An answer): the person reads it, may edit it, and
// sends it with the composer's main button, named as on the gate's card, through the card's own routes.

const KEY = "fact:acme/gate-g1.needs_human-1";
const CHAT: Schemas["GateChat"] = {
  key: KEY,
  project: "acme",
  run_id: "r1",
  running: true,
  gate_run_id: "g1",
  gate_project: "acme",
  task_key: "gh:acme/app#7",
  gate_id: "needs_human-1",
  gate_open: true,
  question: "Keep the **old** column names?",
  human_need: "instruction",
  holds_plan: false,
};
const NO_SPEC = runDetail({ ...RUN, task_key: KEY, steps: [] });

function propose(decision: string, instructions: string) {
  const gate_answer = { decision, instructions };
  serve({ ...SESSION, output: { create: [], edit: [], gate_answer } }, NO_SPEC);
}

/** The chat of a gate as `chat` changes it, recording what is sent to the gate's run. */
function open(chat: Partial<Schemas["GateChat"]> = {}) {
  const sent: unknown[] = [];
  server.use(
    http.get("/api/v1/runs/{run_id}/gates/{gate_id}/chat", ({ response }) =>
      response(200).json({ ...CHAT, ...chat }),
    ),
    http.post("/api/v1/runs/{run_id}/gates/{gate_id}", async ({ params, request, response }) => {
      sent.push({ gate: `${params.run_id}/${params.gate_id}`, ...(await request.json()) });
      return response(200).json({ run_id: params.run_id, human_touches: 1 });
    }),
    http.post("/api/v1/runs/{run_id}/stop", async ({ params, request, response }) => {
      sent.push({ stop: params.run_id, ...(await request.json()) });
      return response(202).json({} as never);
    }),
  );
  const { client } = renderWithRouter(<GateChat project="acme" taskKey={KEY} />);
  return { sent, client };
}

const button = (name: string) => screen.queryByRole("button", { name });

async function edit(text: string) {
  fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
  fireEvent.change(screen.getByRole("textbox", { name: "Your answer" }), {
    target: { value: text },
  });
}

test("the agent's answer, edited, is sent to the gate by Answer, after what the run asks", async () => {
  propose("approve", "Keep them.");
  const { sent } = open();

  expect(await screen.findByText("old")).toContainHTML("old"); // the question's markdown
  expect(screen.getByText("The run asks")).toBeVisible();
  await edit("Keep them, and alias the new names.");
  fireEvent.click(screen.getByRole("button", { name: "Answer" }));

  await expect
    .poll(() => sent)
    .toEqual([
      {
        gate: "g1/needs_human-1",
        decision: "approve",
        note: "Keep them, and alias the new names.",
      },
    ]);
  expect(await screen.findByRole("listitem", { name: "Answered" })).toBeInTheDocument();
  expect(button("Answer")).toBeNull();
});

test.each([
  ["action", "approve", ["Done"]],
  ["retry", "approve", ["Try again"]],
  [null, "approve", ["Don't deploy", "Deploy"]],
  [null, "reject", ["Deploy", "Don't deploy"]],
])("a gate needing %s offers its card's buttons (%s)", async (need, decision, names) => {
  propose(decision, "");
  open({ human_need: need, approve_label: "Deploy", decline_label: "Don't deploy" });

  await screen.findByRole("button", { name: names[0] ?? "" });
  const shown = screen
    .getAllByRole("button")
    .map((each) => each.textContent)
    .filter((text) => names.includes(text));
  expect(shown).toEqual(names); // the one the agent recommends last, as the main one
});

test("Stop the run stops it with the panel's reason", async () => {
  propose("reject", "Webhooks are replaced next month.");
  const { sent } = open();

  fireEvent.click(await screen.findByRole("button", { name: "Stop the run" }));

  await expect
    .poll(() => sent)
    .toEqual([{ stop: "g1", reason: "Webhooks are replaced next month.", force: false }]);
});

test("an edit stays when the agent proposes another answer, until the person takes the agent's", async () => {
  propose("approve", "Keep them.");
  const { client, sent } = open();
  await edit("Mine.");

  propose("approve", "Rename them.");
  await act(() => client.invalidateQueries({ queryKey: ["runs", "session"] }));
  expect(screen.getByRole("textbox", { name: "Your answer" })).toHaveValue("Mine.");
  fireEvent.click(screen.getByRole("button", { name: "Use the agent's version" }));
  expect(await screen.findByText("Rename them.")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Answer" }));

  await expect.poll(() => sent).toMatchObject([{ note: "Rename them." }]);
});

test("an edit stays when another run takes over the chat, and Edit alone takes the focus", async () => {
  propose("approve", "Keep them.");
  const { client, sent } = open();
  await edit("Mine.");
  expect(screen.getByRole("textbox", { name: "Your answer" })).toHaveFocus();

  // paused, then a message: the chat goes on in a new run
  server.use(
    http.get("/api/v1/runs/{run_id}/gates/{gate_id}/chat", ({ response }) =>
      response(200).json({ ...CHAT, run_id: "r2" }),
    ),
  );
  await act(() => client.invalidateQueries({ queryKey: ["runs", "gate-chat"] }));

  // the new run's page shows the text, its field closed
  await expect.poll(() => screen.queryByRole("textbox", { name: "Your answer" })).toBeNull();
  expect(await screen.findByText("Mine.")).toBeVisible();
  fireEvent.click(screen.getByRole("button", { name: "Answer" }));
  await expect.poll(() => sent).toMatchObject([{ note: "Mine." }]);
});

test("with no answer proposed, there is no button that sends one, and no panel", async () => {
  serve({ ...SESSION, output: { create: [], edit: [] } }, NO_SPEC);
  open();

  expect(await screen.findByRole("button", { name: "Send" })).toBeInTheDocument();
  expect(button("Answer")).toBeNull();
  expect(screen.queryByRole("region", { name: "Answer" })).toBeNull();
});

test("an ended chat of fact's former gate workflow still opens", async () => {
  const run = runDetail({
    ...NO_SPEC,
    workflow_type: "gate_chat",
    status: "finished",
    outcome: "stopped",
  });
  serve(SESSION, run);
  open({ running: false, gate_open: false });

  expect(await screen.findByText("Archived items too: the spec does not say.")).toBeVisible();
  expect(screen.queryByRole("textbox", { name: "Message" })).toBeNull();
});
