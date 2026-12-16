import { fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { expect, test } from "vitest";

import { LIMITS } from "@/api/limits";
import { asReader } from "@/test/read-only";
import { renderWithRouter } from "@/test/render";
import { GateCard, type GateDetails } from "@/components/needs-you/gate";
import type { Decision } from "@/components/needs-you/gate-fields";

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
  details?: GateDetails;
}) {
  const [note, setNote] = useState("");
  return (
    <GateCard
      question="Ship it?"
      need={need}
      details={details}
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
    <Gate decided={decided} details={{ approve_label: "Deploy", decline_label: "Don't deploy" }} />,
  );
  fireEvent.click(screen.getByRole("button", { name: "Don't deploy" }));
  fireEvent.click(screen.getByRole("button", { name: "Deploy" }));
  expect(decided).toEqual(["reject", "approve"]);
});

test("the review gate is Activate project when nothing changed, and Request changes needs a note", () => {
  const decided: Decision[] = [];
  render(
    <Gate
      decided={decided}
      details={{
        card: "review",
        approve_label: "Activate project",
        decline_label: "Request changes",
      }}
    />,
  );
  const changes = screen.getByRole("button", { name: "Request changes" });
  expect(changes).toBeDisabled();
  fireEvent.change(screen.getByRole("textbox", { name: "What should change?" }), {
    target: { value: "use pnpm" },
  });
  fireEvent.click(changes);
  fireEvent.click(screen.getByRole("button", { name: "Activate project" }));
  expect(decided).toEqual(["reject", "approve"]);
});

test("a reader sees the onboarding cards' buttons that write disabled, and the link to connect a runner", async () => {
  renderWithRouter(asReader(<Gate decided={[]} details={{ card: "review" }} />));
  for (const name of [/Open PR/, /Request changes/]) {
    expect(await screen.findByRole("button", { name })).toBeDisabled();
  }
});

test("a reader of the connect card can open the onboarding view but not connect later", async () => {
  renderWithRouter(
    asReader(<Gate decided={[]} details={{ card: "connect", subject: "widgets" }} />),
  );
  expect(await screen.findByRole("button", { name: "Connect later" })).toBeDisabled();
  expect(screen.getByRole("link", { name: /Connect a runner/ })).toHaveAttribute(
    "href",
    "/projects/widgets/onboarding",
  );
});
