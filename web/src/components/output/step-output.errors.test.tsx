import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";

import { StepOutput } from "@/components/output/step-output";
import { STEP, showTranscript } from "@/components/output/step-output.fixtures";
import { renderWithQuery } from "@/test/render";
import { serveOutput } from "@/test/output";
import { server } from "@/test/server";

// Errors in plain sight, row numbers, the error stepper and search (docs/spec/11-ui-and-notifications.md, Step
// output): the session is refused by a usage limit, then its subagent's tests fail inside its folded line, and the
// step itself fails.

const EVENTS = [
  { event: "message", role: "assistant", text: "Looking at the widget." },
  { event: "tool_call", id: "call_ls", name: "Bash", input: { command: "ls src" } },
  { event: "tool_result", id: "call_ls", output: "widget.py" },
  { event: "notice", notice_type: "rate_limit", severity: "error", text: "Usage limit reached" },
  { event: "tool_call", id: "call_agent", name: "Agent", input: { subagent_type: "Explore" } },
  { event: "message", role: "assistant", text: "Running them.", parent_id: "call_agent" },
  {
    event: "tool_call",
    id: "call_grep",
    name: "Grep",
    input: { pattern: "widget" },
    parent_id: "call_agent",
  },
  {
    event: "tool_call",
    id: "call_pytest",
    name: "Bash",
    input: { command: "uv run pytest" },
    parent_id: "call_agent",
  },
  { event: "tool_result", id: "call_grep", output: "src/widget.py", parent_id: "call_agent" },
  {
    event: "tool_result",
    id: "call_pytest",
    output: "1 failed",
    is_error: true,
    parent_id: "call_agent",
  },
  { event: "tool_result", id: "call_agent", output: "The tests fail." },
  { event: "message", role: "assistant", text: "Done." },
]
  .map((event) => JSON.stringify(event) + "\n")
  .join("");

const FAILED: Schemas["StepOut"] = { ...STEP, outcome: "failed_error", outputs: {} };

function show(events = EVENTS, step = FAILED) {
  server.use(serveOutput("transcript", [events]).handler, serveOutput("log", []).handler);
  renderWithQuery(<StepOutput step={step} />);
}

/** The numbers in a pane's gutter, row by row ("" for a row without one). */
function numbers(list: HTMLElement): string[] {
  return within(list)
    .getAllByRole("listitem")
    .map((row) => row.firstElementChild?.firstElementChild?.textContent ?? "");
}

test("each pane numbers its rows, and opening a folded line changes no number", async () => {
  showTranscript();

  const main = await screen.findByRole("list", { name: "Transcript" });
  const before = numbers(main);
  expect(before.slice(0, 3)).toEqual(["1", "2", "3"]);

  fireEvent.click(within(main).getByRole("button", { name: /^Worked 7s/ }));

  expect(within(main).getByRole("group", { name: "Tool calls" })).toBeInTheDocument();
  expect(numbers(main)).toEqual(before);

  fireEvent.click(within(main).getByRole("button", { name: /Explore/ }));
  const pane = screen.getByRole("list", { name: "Transcript of Explore" });
  // its own rows from 1; what it returned has no number
  expect(numbers(pane)).toEqual(["1", "2", "3", ""]);
});

test("a folded line counts its failed calls in the failed colour, a subagent line the errors it holds", async () => {
  show();

  const main = await screen.findByRole("list", { name: "Transcript" });
  expect(within(main).getByRole("button", { name: /Explore.*1 error/ })).toBeInTheDocument();
  // the folded line with no failure says none
  expect(within(main).getByRole("button", { name: "Worked · ran 1 command" })).toBeInTheDocument();

  fireEvent.click(within(main).getByRole("button", { name: /Explore/ }));
  const pane = screen.getByRole("list", { name: "Transcript of Explore" });
  expect(
    within(pane).getByRole("button", { name: "Worked · ran 1 search · ran 1 command · 1 failed" }),
  ).toBeInTheDocument();
  expect(within(pane).getByText("1 failed")).toHaveClass("text-status-failed");
});

test("the stepper moves to each error, opening the subagent and folded line holding it, and wraps", async () => {
  show();

  const stepper = await screen.findByRole("group", { name: "Errors" });
  // the usage limit, the subagent's failed test run, the step's failed end
  expect(stepper).toHaveTextContent("3 errors");
  expect(screen.queryByRole("region", { name: "Subagent Explore" })).not.toBeInTheDocument();

  fireEvent.click(within(stepper).getByRole("button", { name: "Next error" }));
  const limit = screen.getByText("Usage limit reached").closest("[data-highlight]");
  expect(limit).toHaveAttribute("data-highlight", "error");

  fireEvent.click(within(stepper).getByRole("button", { name: "Next error" }));
  const pane = screen.getByRole("region", { name: "Subagent Explore" });
  const calls = within(pane).getByRole("group", { name: "Tool calls" });
  const call = within(calls)
    .getByText(/^Bash: uv run pytest/)
    .closest("details");
  expect(call).toHaveAttribute("data-highlight", "error");
  expect(call).toHaveProperty("open", true);
  expect(within(calls).getByText("1 failed", { selector: "pre" })).toBeInTheDocument();

  fireEvent.click(within(stepper).getByRole("button", { name: "Previous error" }));
  fireEvent.click(within(stepper).getByRole("button", { name: "Previous error" }));
  // from the first, back to the last: the step's own failure
  const end = screen.getByText("Step failed · failed_error").closest("[data-highlight]");
  expect(end).toHaveAttribute("data-highlight", "error");
  expect(screen.queryByRole("region", { name: "Subagent Explore" })).not.toBeInTheDocument();
});

test("a transcript without errors shows no stepper", async () => {
  const clean = EVENTS.split("\n")
    .filter((line) => !line.includes("is_error") && !line.includes('"severity":"error"'))
    .join("\n");
  show(clean, STEP);

  expect(await screen.findByText("Looking at the widget.")).toBeInTheDocument();
  expect(screen.queryByRole("group", { name: "Errors" })).not.toBeInTheDocument();
  expect(screen.queryByText(/failed/)).not.toBeInTheDocument();
});

test("search finds messages, tool inputs, results and notices, and opens the folded line holding a match", async () => {
  showTranscript();
  const main = await screen.findByRole("list", { name: "Transcript" });
  const search = screen.getByRole("searchbox", { name: "Search the transcript" });

  fireEvent.change(search, { target: { value: "assert widget" } }); // a result
  expect(screen.getByText("1 of 1")).toBeInTheDocument();
  const calls = within(main).getByRole("group", { name: "Tool calls" });
  expect(within(calls).getByText("assert widget", { selector: "mark" })).toBeInTheDocument();
  expect(
    within(calls)
      .getByText(/^Read: \/workspace\/src\/test_widget\.py/)
      .closest("details"),
  ).toHaveProperty("open", true);

  fireEvent.change(search, { target: { value: "ls src" } }); // an input
  expect(screen.getByText("1 of 1")).toBeInTheDocument();
  expect(within(main).getByText("ls src", { selector: "mark" })).toBeInTheDocument();

  fireEvent.change(search, { target: { value: "widget code" } }); // a message
  expect(within(main).getByText("widget code", { selector: "mark" })).toBeInTheDocument();

  fireEvent.change(search, { target: { value: "callers of widget" } }); // in a subagent
  const pane = screen.getByRole("region", { name: "Subagent Explore" });
  expect(within(pane).getByText("callers of widget", { selector: "mark" })).toBeInTheDocument();

  fireEvent.change(search, { target: { value: "widget" } });
  const position = screen.getByText(/^1 of \d+$/);
  fireEvent.keyDown(search, { key: "Enter", shiftKey: true });
  expect(position.textContent).toMatch(/^(\d+) of \1$/); // back from the first to the last
});

test("search finds a notice", async () => {
  show();
  await screen.findByRole("list", { name: "Transcript" });

  fireEvent.change(screen.getByRole("searchbox", { name: "Search the transcript" }), {
    target: { value: "usage limit" },
  });

  expect(screen.getByText("1 of 1")).toBeInTheDocument();
  expect(screen.getByText("Usage limit", { selector: "mark" })).toBeInTheDocument();
});
