import { expect, test } from "vitest";

import { buildTranscript, type TranscriptEvent } from "@/lib/transcript";
import { turnWork } from "@/lib/turn-transcript";
import { agentStatus } from "@/lib/work-summary";

const call = (id: string, name: string, input: object = {}): TranscriptEvent => ({
  event: "tool_call",
  id,
  name,
  input,
});
const result = (id: string, output = ""): TranscriptEvent => ({ event: "tool_result", id, output });
const says = (text: string): TranscriptEvent => ({ event: "message", role: "assistant", text });
// The sentence says nothing the views read: the task's fields do.
const task = (status: string, at: string): TranscriptEvent => ({
  event: "notice",
  notice_type: "background_task",
  text: "Reworded",
  background_task: {
    task_id: "a1",
    task_type: "agent",
    task_status: status,
    description: "Split the files",
    tool_call_id: "t1",
  },
  at,
});

const AGENT = [
  call("t1", "Agent", { description: "Split the files" }),
  task("started", "2026-12-16T10:00:00Z"),
  result("t1", "Async agent launched successfully."),
  { ...call("k1", "Read"), parent_id: "t1" },
];

// A background agent's call returns at once, which says nothing of how it went: its notices do.
test.each([
  { last: undefined, ended: false, status: "running" },
  { last: undefined, ended: true, status: "unfinished" },
  { last: "completed", ended: true, status: "done" },
  { last: "failed", ended: true, status: "failed" },
  { last: "stopped", ended: true, status: "stopped" },
])("a background agent whose last word is $last is $status (ended: $ended)", (each) => {
  const end = each.last ? [task(each.last, "2026-12-16T10:01:00Z")] : [];
  const session = buildTranscript([...AGENT, ...end], undefined, each.ended);

  const { background, agents, calls } = turnWork(session);
  expect(background).toMatchObject([
    { taskType: "agent", title: "Split the files", status: each.status },
  ]);
  expect(background[0]?.agent && agentStatus(background[0].agent)).toBe(each.status);
  expect([agents, calls]).toEqual([[], []]); // listed once, not among its own work
});

test("a turn waits only while it stopped and its background work goes on", () => {
  const stopped = [
    ...AGENT,
    says("Two agents are at it."),
    { event: "progress", text: "result 1" },
  ];
  const waits = (events: TranscriptEvent[]) => turnWork(buildTranscript(events)).waiting;

  expect(waits(AGENT)).toBe(false);
  expect(waits(stopped)).toBe(true);
  expect(waits([...stopped, call("t2", "Bash")])).toBe(false); // woken
  expect(waits([...stopped, task("completed", "2026-12-16T10:01:00Z")])).toBe(false);
});

test("the reply is the answer's; words before an answer with another reply are among what it did", () => {
  const work = [says("Let me look."), call("t1", "Bash"), result("t1"), says("Nearly done.")];
  const texts = (events: TranscriptEvent[]) => {
    const { items, reply } = turnWork(buildTranscript(events));
    return { reply, folded: items.flatMap((item) => (item.itemType === "text" ? item.text : [])) };
  };

  expect(texts(work)).toEqual({ reply: "Nearly done.", folded: ["Let me look."] });
  expect(texts([...work, call("t2", "StructuredOutput", { reply: "It is fixed." })])).toEqual({
    reply: "It is fixed.",
    folded: ["Let me look.", "Nearly done."],
  });
});
