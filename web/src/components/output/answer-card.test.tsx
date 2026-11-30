import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import { AnswerCard } from "@/components/output/transcript-items";

test("the answer's JSON view shows the structured output and copies it", async () => {
  const writeText = vi.fn(() => Promise.resolve());
  Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
  const structured = { status: "done", summary: "Fixed it", files: ["a.py"] };
  render(
    <AnswerCard
      answer={{
        isError: false,
        subtype: "success",
        text: "",
        structured,
        costUsd: 0.5,
        tokensIn: 10,
        tokensOut: 5,
        turns: undefined,
        durationMs: undefined,
      }}
    />,
  );

  expect(screen.getByText("Fixed it")).toBeInTheDocument();
  fireEvent.click(screen.getByRole("button", { name: "JSON" }));
  const json = JSON.stringify(structured, null, 2);
  expect(screen.getByText(/"summary": "Fixed it"/)).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: "Copy answer JSON" }));
  await waitFor(() => {
    expect(writeText).toHaveBeenCalledWith(json);
  });
});
