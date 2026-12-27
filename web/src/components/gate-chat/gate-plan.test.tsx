import { act, fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { GateChat } from "@/components/gate-chat/gate-chat";
import { COMPLETE, PROPOSAL, QUESTIONS, RUN, SESSION, serve } from "@/routes/plan.fixtures";
import { runDetail } from "@/test/fixtures";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// How a gate's chat ends (docs/spec/planning-sessions.md, How a chat on a task ends): with the gate's answer, which the
// person sends, or with a plan about the gated run's task, which they commit as in a planning chat.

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
  question: "Keep the old column names?",
  human_need: "instruction",
  holds_plan: true,
};
const ANSWER = { decision: "approve", instructions: "Keep them." };
const NO_SPEC = runDetail({ ...RUN, task_key: KEY, steps: [] });

function open(session: Schemas["SessionStatus"], holdsPlan = true) {
  const served = serve(session, NO_SPEC);
  server.use(
    http.get("/api/v1/runs/{run_id}/gates/{gate_id}/chat", ({ response }) =>
      response(200).json({ ...CHAT, holds_plan: holdsPlan }),
    ),
  );
  const { client } = renderWithRouter(<GateChat project="acme" taskKey={KEY} />);
  return { ...served, client };
}

test("with no plan, a gate's chat offers its answer to send and nothing to commit", async () => {
  open({ ...SESSION, output: { create: [], edit: [], gate_answer: ANSWER } }, false);

  expect(await screen.findByRole("button", { name: "Answer" })).toBeEnabled();
  expect(screen.queryByRole("button", { name: /Commit plan/ })).toBeNull();
});

test("what the agent asks shows on the composer, and the gate's answer waits for the person's", async () => {
  const output = { create: [], edit: [], gate_answer: ANSWER };
  open({ ...SESSION, output, questions: QUESTIONS }, false);

  expect(await screen.findByRole("group", { name: "The agent asks" })).toHaveTextContent("1 of 3");
  expect(screen.getByRole("button", { name: "Answer" })).toBeDisabled();
});

test("a plan shows in its panel, names the gated run's task, and Commit plan commits it", async () => {
  const { calls } = open({ ...COMPLETE, output: { ...PROPOSAL, subject: "replaced" } });

  const plan = await screen.findByRole("region", { name: "Plan" });
  expect(await within(plan).findByText(/The commit closes/)).toHaveTextContent(/#7 as not planned/);
  expect(screen.queryByRole("button", { name: "Answer" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: /Commit plan/ }));

  await expect.poll(() => calls).toEqual(["commit"]);
});

test("the gate's answer that goes with a plan is stored in it as edited, and the plan waits for it", async () => {
  const output = {
    ...PROPOSAL,
    subject: "goes_on",
    decisions: ["Names stay."],
    gate_answer: ANSWER,
  };
  const { edits } = open({ ...COMPLETE, output });
  fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
  const field = screen.getByDisplayValue("Keep them.");
  expect(screen.getByRole("button", { name: /Commit plan/ })).toBeEnabled();

  fireEvent.change(field, { target: { value: "Keep them as aliases." } });
  expect(screen.getByRole("button", { name: /Commit plan/ })).toBeDisabled();
  fireEvent.blur(field);

  // whole, the rest of the plan with it
  await expect
    .poll(() => edits)
    .toEqual([
      { ...output, gate_answer: { decision: "approve", instructions: "Keep them as aliases." } },
    ]);
});

test("an edit stored in the plan is stored again over the agent's next answer", async () => {
  const output = { ...PROPOSAL, subject: "goes_on", gate_answer: ANSWER };
  const { edits, client } = open({ ...COMPLETE, output });
  fireEvent.click(await screen.findByRole("button", { name: "Edit" }));
  const field = screen.getByDisplayValue("Keep them.");
  fireEvent.change(field, { target: { value: "Mine." } });
  fireEvent.blur(field);
  await expect.poll(() => edits).toHaveLength(1);

  const next = { ...output, gate_answer: { ...ANSWER, instructions: "Rename them." } };
  serve({ ...COMPLETE, output: next }, NO_SPEC);
  server.use(
    http.put("/api/v1/runs/{run_id}/session/output", async ({ request, response }) => {
      edits.push(((await request.json()) as { output: unknown }).output);
      return response(200).json({ run_id: "r1", human_touches: 1 });
    }),
  );
  await act(() => client.invalidateQueries({ queryKey: ["runs", "session"] }));

  await expect.poll(() => edits.at(-1)).toMatchObject({ gate_answer: { instructions: "Mine." } });
  expect(screen.getByRole("textbox", { name: "Your answer" })).toHaveValue("Mine.");
});
