import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { expect, test } from "vitest";

import { LIMITS } from "@/api/limits";
import { GateCard, type Decision } from "@/components/needs-you/gate";

// A gate's answer longer than the API takes (`GateAnswerIn.note`) is refused with a 422 the person cannot read: the
// field says so and Approve and Reject (or Done and Answer, for a gate asking a need) wait until it is shortened (DESIGN.md, Components: Field, Limit).

const MAX = LIMITS.GateAnswerIn.note;

function Gate({
  decided,
  need = null,
}: {
  decided: Decision[];
  need?: "action" | "instruction" | null;
}) {
  const [note, setNote] = useState("");
  return (
    <GateCard
      question="Ship it?"
      need={need}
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

test("an answer past the API's limit marks the field, shows the counter and turns Approve and Reject off", () => {
  const decided: Decision[] = [];
  render(<Gate decided={decided} />);
  const answer = screen.getByRole("textbox", { name: "Your answer" });
  const approve = screen.getByRole("button", { name: "Approve" });
  const reject = screen.getByRole("button", { name: "Reject" });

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
  expect(reject).toBeDisabled();
  const form = answer.closest("form");
  if (form) fireEvent.submit(form);
  expect(form).not.toBeNull();
  expect(decided).toEqual([]);

  fireEvent.change(answer, { target: { value: "short" } });
  expect(screen.queryByTestId("limit-counter")).toBeNull();
  fireEvent.click(reject);
  expect(decided).toEqual(["reject"]);
});

test.each([
  ["action", "Instructions (optional)", "Done"],
  ["instruction", "Your answer", "Answer"],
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
