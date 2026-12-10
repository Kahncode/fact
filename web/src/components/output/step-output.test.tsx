import { fireEvent, screen, within } from "@testing-library/react";
import { HttpResponse } from "msw";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { StepOutput } from "@/components/output/step-output";
import { renderWithQuery } from "@/test/render";
import { serveOutput } from "@/test/output";
import { http, server } from "@/test/server";
import events from "@/test/events.jsonl?raw";

// A recorded transcript of fact's events: the agent reads code, has a subagent find the widget's callers while it runs
// the tests (which fail), and answers; its usage comes in `usage` events, its answer is the step's outputs. The step's
// prompt is its input; its session ran in `/workspace`.

const STEP: Schemas["StepOut"] = {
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

function showTranscript({ edits = false, step = STEP } = {}) {
  const text = edits ? events + EDITS : events;
  const middle = text.indexOf("call_r2"); // a chunk ending inside a line
  server.use(
    serveOutput("transcript", [text.slice(0, middle), text.slice(middle)]).handler,
    serveOutput("log", []).handler,
  );
  renderWithQuery(<StepOutput step={step} />);
}

/** The paragraph whose whole text is `text` (a usage line spans several elements). */
function line(text: string) {
  return (_: string, element: Element | null) =>
    element?.tagName === "P" && element.textContent === text;
}

function tabNames() {
  const tabs = within(screen.getByRole("tablist", { name: "Output" })).getAllByRole("tab");
  return tabs.map((tab) => tab.textContent);
}

test("tool calls between two messages fold into one line that opens on each call and its result", async () => {
  showTranscript();

  expect(await screen.findByText("I'll look at the widget code first.")).toBeInTheDocument();
  expect(screen.getByText("Make the widget return 1.")).toBeInTheDocument(); // the prompt
  expect(screen.queryByText("compacting the context")).not.toBeInTheDocument(); // progress is the log's
  const work = screen.getByRole("button", { name: "Worked 7s · ran 1 command · read 2 files" });
  expect(screen.queryByText("Bash: List the sources")).not.toBeInTheDocument();

  fireEvent.click(work);

  const calls = screen.getByRole("group", { name: "Tool calls" });
  expect(within(calls).getByText("Bash: List the sources")).toBeInTheDocument();
  expect(within(calls).getByText("Read: /workspace/src/widget.py")).toBeInTheDocument();
  expect(within(calls).getByText(/assert widget\(\) == 1/)).toBeInTheDocument();
});

test("a subagent's messages show in its own pane under the call that started it, not in the main transcript", async () => {
  showTranscript();

  const main = await screen.findByRole("list", { name: "Transcript" });
  expect(screen.queryByText("Searching for callers of widget().")).not.toBeInTheDocument();
  // the Bash call beside the Agent one keeps its own row
  expect(
    within(main).getByRole("button", { name: "Worked 2s · ran 1 command" }),
  ).toBeInTheDocument();

  fireEvent.click(within(main).getByRole("button", { name: /Explore.*Find the widget's callers/ }));

  const pane = screen.getByRole("region", { name: "Subagent Explore" });
  expect(within(pane).getByText("Searching for callers of widget().")).toBeInTheDocument();
  expect(within(pane).getByText("Only the test calls it.")).toBeInTheDocument();
  expect(within(pane).getByText("Only src/test_widget.py calls widget().")).toBeInTheDocument(); // what it returned
  expect(within(main).queryByText("Only the test calls it.")).not.toBeInTheDocument();
});

test("a live transcript follows new events, its bar showing the usage they reported last", async () => {
  const stream = serveOutput(
    "transcript",
    [events.split("\n").slice(0, 5).join("\n") + "\n"],
    false,
  );
  server.use(stream.handler, serveOutput("log", [], false).handler);
  renderWithQuery(
    <StepOutput step={{ ...STEP, status: "running", outcome: null, outputs: null }} />,
  );

  expect(
    await screen.findByText(line("cost unknown · 12.8K tokens in · 40 out · 1 turns")),
  ).toBeInTheDocument();
  expect(tabNames()).toEqual(["Transcript", "Log"]); // no answer while it runs

  const send = await stream.live;
  send(
    [
      { event: "message", role: "assistant", text: "Still reading." },
      { event: "usage", usage: { tokens_in: 20000, tokens_out: 70, cost_usd: 0.1, turns: 2 } },
    ]
      .map((event) => JSON.stringify(event) + "\n")
      .join(""),
  );

  expect(await screen.findByText("Still reading.")).toBeInTheDocument();
  expect(screen.getByText(line("$0.10 · 20K tokens in · 70 out · 2 turns"))).toBeInTheDocument();
});

test("the transcript downloads fact's events, and the raw transcript beside them", async () => {
  showTranscript();

  const raw = await screen.findByRole("link", { name: "Raw transcript" });
  expect(raw).toHaveAttribute("href", "/api/v1/artifacts/runs/r1/implement/1/transcript.jsonl");
  expect(screen.getByRole("link", { name: "Download" })).toHaveAttribute(
    "href",
    "/api/v1/artifacts/runs/r1/implement/1/events.jsonl",
  );
});

test("the tabs run from the step's transcript to its output, the answer a card with its tokens and cost", async () => {
  showTranscript();

  await screen.findByText("I'll look at the widget code first.");
  expect(tabNames()).toEqual(["Transcript", "Log", "Output"]); // no inputs recorded, no edits
  expect(screen.getByRole("tab", { name: "Transcript" })).toHaveAttribute("aria-selected", "true");
  expect(screen.queryByRole("region", { name: "Answer" })).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole("tab", { name: "Output" }));
  const answer = screen.getByRole("region", { name: "Answer" });
  expect(answer).toHaveTextContent("done");
  expect(answer).toHaveTextContent("Made the widget return 1, covered by test_widget.");
  expect(within(answer).getByRole("listitem")).toHaveTextContent("The widget keeps its name.");
  // nothing recorded on the step: the usage its events reported last
  expect(answer).toHaveTextContent("$0.42 · 80K tokens in · 900 out · 6 turns · 22s");
});

test("a step that ended without an answer shows its outcome and its last message", async () => {
  const step = { ...STEP, outcome: "failed_error", outputs: {}, tokens_in: 5000, tokens_out: 50 };
  showTranscript({ step });

  fireEvent.click(await screen.findByRole("tab", { name: "Output" }));
  const answer = screen.getByRole("region", { name: "Answer" });
  expect(answer).toHaveTextContent("failed_error");
  expect(answer).toHaveTextContent("Done: the widget returns 1.");
  expect(answer).toHaveTextContent("cost unknown · 5K tokens in · 50 out · 22s"); // as the step recorded it
});

test("files edited lists each file with its lines, and a file opens its call in the transcript", async () => {
  showTranscript({ edits: true });

  fireEvent.click(await screen.findByRole("tab", { name: "Files edited" }));
  const files = screen.getByRole("list", { name: "Files edited" });
  const [widget, notes] = within(files).getAllByRole("button");
  // relative to the session's folder
  expect(widget).toHaveTextContent(/^src\/widget\.py1 edit\+2−1$/);
  expect(notes).toHaveTextContent(/^notes\.md1 failed0 edits\+0−0$/); // the failed write counts nowhere

  if (!widget) throw new Error("no file row");
  fireEvent.click(widget);

  expect(screen.getByRole("tab", { name: "Transcript" })).toHaveAttribute("aria-selected", "true");
  const calls = await screen.findByRole("group", { name: "Tool calls" });
  expect(within(calls).getByText("Edit: /workspace/src/widget.py")).toBeInTheDocument();
});

test("an agent step's prompt has its own tab, as the agent got it; Inputs holds the recorded values", async () => {
  const inputs = {
    harness: "claude-code",
    prompt: "implement",
    context: { task_title: "Add a widget" },
    prompt_artifact: "runs/r1/implement/1/the-prompt.md",
  };
  server.use(
    serveOutput("transcript", []).handler,
    serveOutput("log", []).handler,
    http.untyped.get("/api/v1/artifacts/runs/r1/implement/1/the-prompt.md", () =>
      HttpResponse.text(["<task>", "Add a widget", "</task>"].join("\n")),
    ),
  );
  renderWithQuery(<StepOutput step={{ ...STEP, inputs }} />);

  fireEvent.click(await screen.findByRole("tab", { name: "Prompt" }));
  // as sent: tags kept, not rendered away
  expect(screen.getByRole("tabpanel", { name: "Prompt" })).toHaveTextContent(
    "<task> Add a widget </task>",
  );

  fireEvent.click(screen.getByRole("tab", { name: "Inputs" }));
  const fields = screen.getByRole("region", { name: "Input fields" });
  expect(within(fields).getByText("claude-code")).toBeInTheDocument();
  expect(within(fields).getByText("Add a widget")).toBeInTheDocument(); // a nested value, as a field of its own
  expect(within(fields).queryByText("prompt_artifact")).not.toBeInTheDocument();

  fireEvent.click(within(fields).getByRole("button", { name: "JSON" }));
  expect(within(fields).getByText(/"task_title": "Add a widget"/)).toBeInTheDocument();
});

test("an Instructions tab after Inputs lists what the step's session received, oldest first", async () => {
  const log =
    "E   at /workspace/src/a/very/long/path/that/must/not/break/widget.py:12 in render_widget";
  const instructions: Schemas["StepInstruction"][] = [
    {
      author: "ada",
      at: "2026-11-29T09:00:00Z",
      source: "next_run",
      delivery: "context",
      text: "I rotated the key.",
    },
    {
      author: "octo",
      at: "2026-11-29T10:00:10Z",
      source: "add_instruction",
      delivery: "running_session",
      text: `The test fails with:\n${log}`,
    },
  ];
  const inputs = { harness: "claude-code", prompt: "implement" };
  showTranscript({ step: { ...STEP, inputs, instructions } });

  await screen.findByText("I'll look at the widget code first.");
  expect(tabNames()).toEqual(["Inputs", "Instructions", "Transcript", "Log", "Output"]);
  fireEvent.click(screen.getByRole("tab", { name: "Instructions" }));
  const items = within(screen.getByRole("list", { name: "Instructions received" })).getAllByRole(
    "listitem",
  );
  expect(items).toHaveLength(2);
  expect(items[0]).toHaveTextContent(
    /^ada.*Instructions for the next run.*In its context at the start.*I rotated the key\.$/,
  );
  expect(items[1]).toHaveTextContent(/^octo.*Add instruction.*Sent while it ran/);
  // the text as the session got it: its lines kept, a long one scrolling sideways, never broken mid-token
  const text = items[1]?.querySelector("[data-instruction-text]");
  expect(text?.textContent).toBe(`The test fails with:\n${log}`);
  expect(text).toHaveClass("whitespace-pre", "overflow-x-auto");
  expect(text?.className).not.toMatch(/break-all|wrap-anywhere|break-words/);
});

test("a step without instructions has no Instructions tab", async () => {
  showTranscript({ step: { ...STEP, instructions: null } });

  await screen.findByText("I'll look at the widget code first.");
  expect(tabNames()).not.toContain("Instructions");
});

test("a running step lists an instruction it took before its row records it", async () => {
  const step = { ...STEP, status: "running", ended_at: null, instructions: null };
  server.use(serveOutput("transcript", [events]).handler, serveOutput("log", []).handler);
  const steering: Schemas["SteeringStatus"][] = [
    {
      id: "i1",
      text: "use the fixture",
      author: "octo",
      at: "2026-11-29T10:00:10Z",
      state: "delivered",
      delivery: "running_session",
      stage_id: "implement",
      attempt: 1,
    },
    { id: "i2", text: "still queued", author: "octo", at: "2026-11-29T10:00:20Z", state: "queued" },
  ];
  renderWithQuery(<StepOutput step={step} steering={steering} />);

  fireEvent.click(await screen.findByRole("tab", { name: "Instructions" }));
  const items = within(screen.getByRole("list", { name: "Instructions received" })).getAllByRole(
    "listitem",
  );
  expect(items.map((item) => item.querySelector("[data-instruction-text]")?.textContent)).toEqual([
    "use the fixture",
  ]);
});

test("a later attempt of the stage does not list what an earlier attempt took", async () => {
  const step = { ...STEP, attempt: 2, status: "running", ended_at: null, instructions: null };
  server.use(serveOutput("transcript", [events]).handler, serveOutput("log", []).handler);
  const taken = (id: string, text: string, attempt: number): Schemas["SteeringStatus"] => ({
    id,
    text,
    author: "octo",
    at: "2026-11-29T10:00:10Z",
    state: "delivered",
    delivery: "running_session",
    stage_id: "implement",
    attempt,
  });
  const steering = [taken("i1", "taken by attempt 1", 1), taken("i2", "taken by attempt 2", 2)];
  renderWithQuery(<StepOutput step={step} steering={steering} />);

  fireEvent.click(await screen.findByRole("tab", { name: "Instructions" }));
  const items = within(screen.getByRole("list", { name: "Instructions received" })).getAllByRole(
    "listitem",
  );
  expect(items.map((item) => item.querySelector("[data-instruction-text]")?.textContent)).toEqual([
    "taken by attempt 2",
  ]);
});
