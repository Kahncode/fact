import { screen, within } from "@testing-library/react";

import type { Schemas } from "@/api/client";
import { StepOutput } from "@/components/output/step-output";
import { renderWithQuery } from "@/test/render";
import { serveOutput } from "@/test/output";
import { server } from "@/test/server";
import events from "@/test/events.jsonl?raw";

// A recorded transcript of fact's events: the agent reads code, has a subagent find the widget's callers while it runs
// the tests (which fail), and answers; its usage comes in `usage` events, its answer is the step's outputs. The step's
// prompt is its input; its session ran in `/workspace`.

export const STEP: Schemas["StepOut"] = {
  id: "s1",
  run_id: "r1",
  stage_id: "implement",
  name: null,
  executor: "agent",
  attempt: 1,
  status: "finished",
  outcome: "passed",
  harness: "claude-code",
  model: "sonnet",
  queued_at: null,
  started_at: "2026-11-29T10:00:00Z",
  ended_at: "2026-11-29T10:00:22Z",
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
  outputs: {
    status: "done",
    summary: "Made the widget return 1, covered by test_widget.",
    assumptions: ["The widget keeps its name."],
  },
};

// an edit after the answer, in a work row of its own: two lines for one, and a failed write
const EDITS = [
  {
    event: "tool_call",
    id: "call_edit",
    name: "Edit",
    input: {
      file_path: "/workspace/src/widget.py",
      old_string: "return 0",
      new_string: "x = 1\nreturn x\n",
    },
  },
  {
    event: "tool_call",
    id: "call_w",
    name: "Write",
    input: { file_path: "/workspace/notes.md", content: "a" },
  },
  { event: "tool_result", id: "call_edit", output: "ok" },
  { event: "tool_result", id: "call_w", output: "denied", is_error: true },
]
  .map((event) => JSON.stringify(event) + "\n")
  .join("");

export function showTranscript({ edits = false, step = STEP } = {}) {
  const text = edits ? events + EDITS : events;
  const middle = text.indexOf("call_r2"); // a chunk ending inside a line
  server.use(
    serveOutput("transcript", [text.slice(0, middle), text.slice(middle)]).handler,
    serveOutput("log", []).handler,
  );
  renderWithQuery(<StepOutput step={step} />);
}

/** The paragraph whose whole text is `text` (a usage line spans several elements). */
export function line(text: string) {
  return (_: string, element: Element | null) =>
    element?.tagName === "P" && element.textContent === text;
}

export function tabNames() {
  const tabs = within(screen.getByRole("tablist", { name: "Output" })).getAllByRole("tab");
  return tabs.map((tab) => tab.textContent);
}
