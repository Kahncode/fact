import { expect, test } from "vitest";

import { buildTranscript, type TranscriptEvent } from "@/lib/transcript";
import { searchTranscript, transcriptErrors } from "@/lib/transcript-places";

// The main session runs a command that fails, is refused by a usage limit, and has a subagent whose own command
// fails inside its folded line and which itself fails.
const EVENTS: TranscriptEvent[] = [
  { event: "message", role: "assistant", text: "Running the tests." },
  { event: "tool_call", id: "pytest", name: "Bash", input: { command: "uv run pytest" } },
  { event: "tool_result", id: "pytest", output: "3 failed", is_error: true },
  { event: "notice", notice_type: "rate_limit", severity: "error", text: "Usage limit reached" },
  { event: "notice", notice_type: "api_retry", severity: "warning", text: "Retrying" },
  { event: "tool_call", id: "agent", name: "Agent", input: { subagent_type: "Explore" } },
  { event: "message", role: "assistant", text: "Searching.", parent_id: "agent" },
  {
    event: "tool_call",
    id: "grep",
    name: "Grep",
    input: { pattern: "widget" },
    parent_id: "agent",
  },
  { event: "tool_call", id: "ls", name: "Bash", input: { command: "ls nope" }, parent_id: "agent" },
  { event: "tool_result", id: "grep", output: "src/widget.py", parent_id: "agent" },
  { event: "tool_result", id: "ls", output: "No such file", is_error: true, parent_id: "agent" },
  { event: "tool_result", id: "agent", output: "Gave up.", is_error: true },
];

test("the errors are the failed calls, the error notices and the step's failed end, a subagent's in its pane", () => {
  const root = buildTranscript(EVENTS);
  const sub = root.items[4];
  const work = sub?.itemType === "subagent" ? sub.agent.items[1] : undefined;

  expect(transcriptErrors(root, true)).toEqual([
    { path: [], index: 1, work: root.items[1]?.key, call: "pytest" },
    { path: [], index: 2 }, // the usage limit, not the warning
    { path: ["agent"], index: 1, work: work?.key, call: "ls" },
    { path: ["agent"], index: 2 }, // what the subagent returned: it failed
    { path: [], index: 5 }, // the step's own end, after the last row
  ]);
  expect(transcriptErrors(root)).toHaveLength(4);
});

test("a transcript without a failure has no error", () => {
  const root = buildTranscript([
    { event: "message", role: "assistant", text: "Fine." },
    { event: "tool_call", id: "ls", name: "Bash", input: { command: "ls" } },
    { event: "tool_result", id: "ls", output: "a.py" },
    { event: "notice", notice_type: "api_retry", severity: "warning", text: "Retrying" },
  ]);

  expect(transcriptErrors(root)).toEqual([]);
});

test("a search finds messages, tool inputs and results, notices and what a subagent returned", () => {
  const root = buildTranscript(EVENTS);
  const find = (needle: string) =>
    searchTranscript(root, needle).map((place) => [place.path, place.index, place.call]);

  expect(find("searching")).toEqual([[["agent"], 0, undefined]]);
  expect(find("uv run")).toEqual([[[], 1, "pytest"]]); // its label and input, one match
  expect(find("such file")).toEqual([[["agent"], 1, "ls"]]);
  expect(find("usage limit")).toEqual([[[], 2, undefined]]);
  expect(find("gave up")).toEqual([[["agent"], 2, undefined]]);
  expect(find("")).toEqual([]);
});
