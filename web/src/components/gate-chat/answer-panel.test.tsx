import { fireEvent, screen } from "@testing-library/react";
import { expect, test } from "vitest";

import { useAnswerGate } from "@/api/run-actions";
import { AnswerPanel } from "@/components/gate-chat/answer-panel";
import { renderWithQuery } from "@/test/render";
import { http, server } from "@/test/server";

// A gate's chat proposes the gate's answer; the person edits it and sends it as their own, through the gate's own route,
// as an answer typed on the card is (docs/spec/asking-a-person.md, Talking it through).

function Panel() {
  return (
    <AnswerPanel
      answer={useAnswerGate("r1")}
      gateId="needs_human-1"
      question="Keep the old column names?"
      open
      proposal={{ decision: "approve", instructions: "Keep them." }}
      live={false}
    />
  );
}

test("the agent's proposal, edited, is sent to the gate as the person's answer", async () => {
  const answers: unknown[] = [];
  server.use(
    http.post("/api/v1/runs/{run_id}/gates/{gate_id}", async ({ params, request, response }) => {
      answers.push({ gate: `${params.run_id}/${params.gate_id}`, ...(await request.json()) });
      return response(200).json({ run_id: params.run_id, human_touches: 1 });
    }),
  );
  renderWithQuery(<Panel />);
  const field = screen.getByRole("textbox", { name: "Instructions for the run" });
  expect(field).toHaveValue("Keep them.");

  fireEvent.change(field, { target: { value: "Keep them, and add the new names as aliases." } });
  fireEvent.click(screen.getByRole("button", { name: "Send answer" }));

  await expect
    .poll(() => answers)
    .toEqual([
      {
        gate: "r1/needs_human-1",
        decision: "approve",
        note: "Keep them, and add the new names as aliases.",
      },
    ]);
  expect(await screen.findByRole("status")).toHaveTextContent("This gate is answered");
});
