import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { expect, test } from "vitest";

import { LIMITS } from "@/api/limits";
import { GateCard } from "@/components/needs-you/gate";
import type { ChoiceLabels } from "@/components/needs-you/gate-choice";
import type { Decision } from "@/components/needs-you/gate-fields";

// A gate's answer longer than the API takes (`GateAnswerIn.note`) is refused with a 422 the person cannot read: the
// field says so and Approve and Decline (or Done, Answer and Try again, for a gate with a need) wait until it is shortened (DESIGN.md, Components: Field, Limit).

const MAX = LIMITS.GateAnswerIn.note;

function Gate({
  decided,
  need = null,
  labels,
}: {
  decided: Decision[];
  need?: "action" | "instruction" | "retry" | null;
  labels?: ChoiceLabels;
}) {
  const [note, setNote] = useState("");
  return (
    <GateCard
      question="Ship it?"
      need={need}
      labels={labels}
      runId={undefined}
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
    <Gate decided={decided} labels={{ approve_label: "Deploy", decline_label: "Don't deploy" }} />,
  );
  fireEvent.click(screen.getByRole("button", { name: "Don't deploy" }));
  fireEvent.click(screen.getByRole("button", { name: "Deploy" }));
  expect(decided).toEqual(["reject", "approve"]);
});
