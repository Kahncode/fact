import { fireEvent, screen, within } from "@testing-library/react";
import { HttpResponse } from "msw";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { StepOutput } from "@/components/output/step-output";
import { renderWithQuery } from "@/test/render";
import { serveOutput } from "@/test/output";
import { http, server } from "@/test/server";
import transcript from "@/test/transcript.jsonl?raw";

// A recorded `stream-json` transcript: the agent reads code, then asks a `reviewer` subagent, which asks an
// `Explore` subagent of its own, then answers with a structured output. The step's prompt is its input.

const STEP: Schemas["StepOut"] = {
  id: "s1",
  run_id: "r1",
  stage_id: "implement",
  name: null,
  kind: "agent",
  attempt: 1,
  status: "finished",
  outcome: "passed",
  harness: "claude-code",
  model: "sonnet",
  queued_at: null,
  started_at: "2026-11-29T10:00:00Z",
  ended_at: "2026-11-29T10:01:00Z",
  wait_seconds: 0,
  tokens_in: 0,
  tokens_out: 0,
  cache_read_tokens: 0,
  cache_write_tokens: 0,
  cost_usd: null,
  usage_partial: false,
  turns: null,
  peak_context_tokens: null,
  log_ref: null,
  transcript_ref: "runs/r1/implement/1/transcript.jsonl",
  inputs: null,
  outputs: null,
};

// an edit after the answer, in a work row of its own: two lines for one, and a failed write
const EDITS = [
  {
    type: "assistant",
    message: {
      id: "msg_e",
      content: [
        {
          type: "tool_use",
          id: "toolu_edit",
          name: "Edit",
          input: {
            file_path: "/workspace/src/widget.py",
            old_string: "return 0",
            new_string: "x = 1\nreturn x\n",
          },
        },
        {
          type: "tool_use",
          id: "toolu_w",
          name: "Write",
          input: { file_path: "/workspace/notes.md", content: "a" },
        },
      ],
    },
    parent_tool_use_id: null,
  },
  {
    type: "user",
    message: {
      content: [
        { type: "tool_result", tool_use_id: "toolu_edit", content: "ok" },
        { type: "tool_result", tool_use_id: "toolu_w", content: "denied", is_error: true },
      ],
    },
    parent_tool_use_id: null,
  },
]
  .map((message) => JSON.stringify(message) + "\n")
  .join("");

function showTranscript(edits = false) {
  const text = edits ? transcript.trimEnd() + "\n" + EDITS : transcript;
  const middle = text.indexOf("toolu_rev"); // a chunk ending inside a line
  server.use(
    serveOutput("transcript", [text.slice(0, middle), text.slice(middle)]).handler,
    serveOutput("log", []).handler,
    http.untyped.get("/api/v1/artifacts/*", ({ request }) =>
      request.url.endsWith("prompt.md")
        ? HttpResponse.text("# Implement\n\nMake the widget return 1.")
        : new HttpResponse(null, { status: 404 }),
    ),
  );
  renderWithQuery(<StepOutput step={STEP} />);
}

function tabNames() {
  const tabs = within(screen.getByRole("tablist", { name: "Output" })).getAllByRole("tab");
  return tabs.map((tab) => tab.textContent);
}

test("tool calls between two messages fold into one line that opens on each call and its result", async () => {
  showTranscript();

  expect(await screen.findByText("I'll look at the widget code first.")).toBeInTheDocument();
  const work = screen.getByRole("button", { name: "Worked 7s · ran 1 command · read 2 files" });
  expect(screen.queryByText("Bash: List the sources")).not.toBeInTheDocument();

  fireEvent.click(work);

  const calls = screen.getByRole("group", { name: "Tool calls" });
  expect(within(calls).getByText("Bash: List the sources")).toBeInTheDocument();
  expect(within(calls).getByText("Read: /workspace/src/widget.py")).toBeInTheDocument();
  expect(within(calls).getByText(/assert widget\(\) == 1/)).toBeInTheDocument(); // a result in text blocks
});

test("a subagent opens its transcript beside its parent's, and a breadcrumb walks back up", async () => {
  showTranscript();

  const reviewer = await screen.findByRole("button", {
    name: /reviewer.*Review the widget change.*done.*10s/,
  });
  expect(screen.queryByText("Checking which tests cover the widget.")).not.toBeInTheDocument();

  fireEvent.click(reviewer);
  const pane = screen.getByRole("region", { name: "Subagent reviewer" });
  expect(within(pane).getByText("Checking which tests cover the widget.")).toBeInTheDocument();
  expect(within(pane).getByRole("region", { name: "Returned" })).toHaveTextContent("Looks good.");

  fireEvent.click(within(pane).getByRole("button", { name: /Explore.*Find the widget's tests/ }));

  const deeper = screen.getByRole("region", { name: "Subagent Explore" });
  expect(within(deeper).getByRole("navigation", { name: "Subagents" })).toHaveTextContent(
    "Main›reviewer›Explore",
  );
  expect(
    within(deeper).getByRole("button", { name: "Worked 1s · ran 1 file search" }),
  ).toBeInTheDocument();
  expect(within(deeper).getByRole("region", { name: "Returned" })).toHaveTextContent(
    "One test file calls widget(): src/test_widget.py.",
  );
  // its parent's transcript is the one beside it now
  expect(screen.getByRole("list", { name: "Transcript of reviewer" })).toBeInTheDocument();

  fireEvent.click(within(deeper).getByRole("button", { name: "Main" }));
  expect(screen.queryByRole("region", { name: /^Subagent/ })).not.toBeInTheDocument();
  expect(screen.getByRole("list", { name: "Transcript" })).toBeInTheDocument();
});

test("the tabs run from the step's prompt to its answer, the answer a card with its tokens and cost", async () => {
  showTranscript();

  await screen.findByRole("tab", { name: "Inputs" });
  expect(tabNames()).toEqual(["Inputs", "Transcript", "Log", "Answer"]); // no edits: no Files edited
  expect(screen.getByRole("tab", { name: "Transcript" })).toHaveAttribute("aria-selected", "true");
  expect(screen.queryByRole("region", { name: "Answer" })).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole("tab", { name: "Inputs" }));
  expect(screen.getByRole("heading", { name: "Implement" })).toBeInTheDocument();
  expect(screen.getByText("Make the widget return 1.")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("tab", { name: "Answer" }));
  const answer = screen.getByRole("region", { name: "Answer" });
  expect(answer).toHaveTextContent("done");
  expect(answer).toHaveTextContent("Made the widget return 1, covered by test_widget.");
  expect(within(answer).getByRole("listitem")).toHaveTextContent("The widget keeps its name.");
  expect(answer).toHaveTextContent("$0.42 · 80,000 tokens in · 900 out · 6 turns · 22s");
});

test("files edited lists each file with its lines, and a file opens its call in the transcript", async () => {
  showTranscript(true);

  fireEvent.click(await screen.findByRole("tab", { name: "Files edited" }));
  const files = screen.getByRole("list", { name: "Files edited" });
  const [widget, notes] = within(files).getAllByRole("button");
  expect(widget).toHaveTextContent(/^src\/widget\.py1 edit\+2−1$/);
  expect(notes).toHaveTextContent(/^notes\.md1 failed0 edits\+0−0$/); // the failed write counts nowhere

  if (!widget) throw new Error("no file row");
  fireEvent.click(widget);

  expect(screen.getByRole("tab", { name: "Transcript" })).toHaveAttribute("aria-selected", "true");
  const calls = await screen.findByRole("group", { name: "Tool calls" });
  expect(within(calls).getByText("Edit: /workspace/src/widget.py")).toBeInTheDocument();
});

test("the Inputs tab shows the step's recorded inputs as fields or JSON, then the prompt they name", async () => {
  const inputs = {
    harness: "claude-code",
    prompt: "implement",
    context: { task_title: "Add a widget" },
    prompt_artifact: "runs/r1/implement/1/the-prompt.md",
  };
  server.use(
    serveOutput("transcript", []).handler,
    serveOutput("log", []).handler,
    http.untyped.get("/api/v1/artifacts/*", ({ request }) =>
      request.url.endsWith("the-prompt.md")
        ? HttpResponse.text("# Implement\n\nMake the widget return 1.")
        : new HttpResponse(null, { status: 404 }),
    ),
  );
  renderWithQuery(<StepOutput step={{ ...STEP, inputs }} />);

  fireEvent.click(await screen.findByRole("tab", { name: "Inputs" }));
  const fields = screen.getByRole("region", { name: "Input fields" });
  expect(within(fields).getByText("claude-code")).toBeInTheDocument();
  expect(within(fields).getByText("Add a widget")).toBeInTheDocument(); // a nested value, as a field of its own
  expect(within(fields).queryByText("prompt_artifact")).not.toBeInTheDocument(); // shown below, as the prompt
  const prompt = await screen.findByRole("region", { name: "Prompt" });
  expect(within(prompt).getByRole("heading", { name: "Implement" })).toBeInTheDocument();

  fireEvent.click(within(fields).getByRole("button", { name: "JSON" }));
  expect(within(fields).getByText(/"task_title": "Add a widget"/)).toBeInTheDocument();
});
