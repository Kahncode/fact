import { fireEvent, render, screen, within } from "@testing-library/react";
import { useState } from "react";
import { expect, test } from "vitest";

import { LIMITS } from "@/api/limits";
import { renderWithRouter } from "@/test/render";
import { GateCard, OwnGate } from "@/components/needs-you/gate";
import type { ChoiceLabels } from "@/lib/answer-words";
import type { Decision } from "@/components/needs-you/gate-fields";
import { http, server } from "@/test/server";

// A gate's answer longer than the API takes (`GateAnswerIn.note`) is refused with a 422 the person cannot read: the
// field says so and Approve and Decline (or Done, Answer and Try again, for a gate with a need) wait until it is shortened (DESIGN.md, Components: Field, Limit).

const MAX = LIMITS.GateAnswerIn.note;

function Gate({
  decided,
  need = null,
  details,
}: {
  decided: Decision[];
  need?: "action" | "instruction" | "retry" | null;
  details?: ChoiceLabels;
}) {
  const [note, setNote] = useState("");
  return (
    <GateCard
      question="Ship it?"
      need={need}
      details={details}
      project="acme"
      runId={undefined}
      gateId={undefined}
      controls={{
        note,
        onNote: setNote,
        onDecide: (decision) => decided.push(decision),
        answering: undefined,
      }}
    />
  );
}

test("an answer past the API's limit marks the field, shows the counter and turns Approve and Decline off", () => {
  const decided: Decision[] = [];
  render(<Gate decided={decided} />);
  const answer = screen.getByRole("textbox", { name: "Note (optional)" });
  const approve = screen.getByRole("button", { name: "Approve" });
  const decline = screen.getByRole("button", { name: "Decline" });

  fireEvent.change(answer, { target: { value: "a".repeat(MAX) } });
  expect(answer).not.toHaveAttribute("aria-invalid");
  expect(screen.getByTestId("limit-counter")).toHaveTextContent("4,000 / 4,000");
  expect(approve).toBeEnabled();

  fireEvent.change(answer, { target: { value: "a".repeat(MAX + 1) } });
  expect(answer).toHaveAttribute("aria-invalid", "true");
  expect(screen.getByTestId("limit-counter")).toHaveTextContent("4,001 / 4,000");
  expect(screen.getByRole("alert")).toHaveTextContent(
    "Too long: 4,000 characters at most, this has 4,001.",
  );
  expect(approve).toBeDisabled();
  expect(decline).toBeDisabled();
  const form = answer.closest("form");
  if (form) fireEvent.submit(form);
  expect(form).not.toBeNull();
  expect(decided).toEqual([]);

  fireEvent.change(answer, { target: { value: "short" } });
  expect(screen.queryByTestId("limit-counter")).toBeNull();
  fireEvent.click(decline);
  expect(decided).toEqual(["reject"]);
});

test.each([
  ["action", "Instructions (optional)", "Done"],
  ["instruction", "Your answer", "Answer"],
  ["retry", "Instructions (optional)", "Try again"],
] as const)(
  "a %s gate's text past the API's limit turns %s's submit off",
  (need, label, submit) => {
    const decided: Decision[] = [];
    render(<Gate decided={decided} need={need} />);
    const text = screen.getByRole("textbox", { name: label });
    const button = screen.getByRole("button", { name: submit });

    fireEvent.change(text, { target: { value: "a".repeat(MAX + 1) } });
    expect(text).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByTestId("limit-counter")).toHaveTextContent("4,001 / 4,000");
    expect(button).toBeDisabled();

    fireEvent.change(text, { target: { value: "short" } });
    expect(button).toBeEnabled();
    fireEvent.click(button);
    expect(decided).toEqual(["approve"]);
  },
);

test("checks out of fixes are tried again without a word", () => {
  const decided: Decision[] = [];
  render(<Gate decided={decided} need="retry" />);
  fireEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(decided).toEqual(["approve"]);
});

test("a choice's buttons have the names its workflow gave them", () => {
  const decided: Decision[] = [];
  render(
    <Gate decided={decided} details={{ approve_label: "Deploy", decline_label: "Don't deploy" }} />,
  );
  fireEvent.click(screen.getByRole("button", { name: "Don't deploy" }));
  fireEvent.click(screen.getByRole("button", { name: "Deploy" }));
  expect(decided).toEqual(["reject", "approve"]);
});

// Every gate's card ends with Chat (docs/spec/ui-inbox.md, Answering a gate): it starts the gate's chat, which reads the
// run's branch, in its project's Chats, or opens the one already open. No card offers Discuss or Plan.

const CHAT_KEY = "fact:acme/gate-r1.needs_human-1";

test.each([
  ["a blocked agent's question", "instruction", undefined],
  ["checks out of fixes", "retry", undefined],
  ["a project's own choice", null, { approve_label: "Deploy" }],
] as const)(
  "Chat on %s's card starts the gate's chat with its default message",
  async (_gate, need, details) => {
    const started: string[] = [];
    server.use(
      http.post(
        "/api/v1/runs/{run_id}/gates/{gate_id}/chat",
        async ({ params, request, response }) => {
          started.push((await request.json()).message);
          return response(201).json({
            key: CHAT_KEY,
            project: "acme",
            run_id: "c1",
            running: true,
            gate_run_id: params.run_id,
            gate_project: "acme",
            gate_id: params.gate_id,
            gate_open: true,
            task_key: "gh:acme/app#7",
            holds_plan: false,
            question: "Ship it?",
            human_need: need,
          });
        },
      ),
      http.get("/api/v1/runs/{run_id}/gates/{gate_id}/chat", ({ params, response }) => {
        return response(200).json({
          key: CHAT_KEY,
          project: "acme",
          run_id: null,
          running: false,
          gate_run_id: params.run_id,
          gate_project: "acme",
          gate_id: params.gate_id,
          gate_open: true,
          task_key: "gh:acme/app#7",
          holds_plan: false,
          question: "Ship it?",
          human_need: need,
        });
      }),
    );
    const { router } = renderWithRouter(
      <GateCard
        question="Ship it?"
        need={need}
        details={details}
        project="acme"
        runId="r1"
        gateId="needs_human-1"
        controls={{
          note: "",
          onNote: () => undefined,
          onDecide: () => undefined,
          answering: undefined,
        }}
      />,
    );
    const card = await screen.findByRole("region", { name: "Needs you" });
    expect(within(card).queryByRole("button", { name: /Discuss|Plan/ })).toBeNull();

    fireEvent.click(within(card).getByRole("button", { name: "Chat" }));

    await expect
      .poll(() => router.state.location.pathname)
      .toBe(`/projects/acme/chats/${encodeURIComponent(CHAT_KEY)}`);
    expect(started).toEqual(["Help me answer this."]);
  },
);

test("answering a gate whose chat holds a plan asks first, and sends the answer only once confirmed", async () => {
  const answers: unknown[] = [];
  server.use(
    http.get("/api/v1/runs/{run_id}/gates/{gate_id}/chat", ({ params, response }) =>
      response(200).json({
        key: "fact:acme/gate-r1.needs_human-1",
        project: "acme",
        run_id: "c1",
        running: false,
        gate_run_id: params.run_id,
        gate_project: "acme",
        task_key: "gh:acme/app#7",
        gate_id: params.gate_id,
        gate_open: true,
        question: "Ship it?",
        human_need: null,
        holds_plan: true,
      }),
    ),
    http.post("/api/v1/runs/{run_id}/gates/{gate_id}", async ({ params, request, response }) => {
      answers.push(await request.json());
      return response(200).json({ run_id: params.run_id, human_touches: 1 });
    }),
  );
  renderWithRouter(
    <OwnGate project="acme" runId="r1" gateId="needs_human-1" question="Ship it?" need={null} />,
  );

  fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
  const dialog = await screen.findByRole("dialog", { name: "Discard the chat's plan?" });
  expect(answers).toEqual([]);
  fireEvent.click(within(dialog).getByRole("button", { name: "Answer the gate" }));

  await expect.poll(() => answers).toEqual([{ decision: "approve", note: "" }]);
});
