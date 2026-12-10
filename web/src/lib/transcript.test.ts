import { expect, test } from "vitest";

import { buildTranscript, type Item, type TranscriptEvent } from "@/lib/transcript";

function shape(items: Item[]): unknown[] {
  return items.map((item) => {
    switch (item.itemType) {
      case "text":
        return item.text;
      case "work":
        return item.calls.map((call) => call.id);
      case "subagent":
        return { [item.agent.id]: shape(item.agent.items) };
    }
  });
}

test("a subagent's events nest under its call, splitting the work row around it, to any depth", () => {
  const events: TranscriptEvent[] = [
    { event: "session", session_id: "s", cwd: "/workspace" },
    { event: "tool_call", id: "read", name: "Read" },
    { event: "tool_call", id: "agent", name: "Agent", input: { subagent_type: "Explore" } },
    { event: "tool_call", id: "bash", name: "Bash" },
    { event: "message", role: "assistant", text: "sub", parent_id: "agent" },
    { event: "tool_call", id: "inner", name: "Task", parent_id: "agent" },
    { event: "message", role: "assistant", text: "deeper", parent_id: "inner" },
    { event: "tool_call", id: "grep", name: "Grep", parent_id: "agent" },
    { event: "tool_call", id: "more", name: "Bash" },
  ];
  const root = buildTranscript(events);

  expect(root.cwd).toBe("/workspace");
  expect(shape(root.items)).toEqual([
    ["read"],
    { agent: ["sub", { inner: ["deeper"] }, ["grep"]] },
    ["bash", "more"],
  ]);
  const sub = root.items[1];
  expect(sub?.itemType === "subagent" && sub.agent.name).toBe("Explore");
});

test("events without a parent or a folder stay in the main transcript, as before", () => {
  const root = buildTranscript([
    { event: "session", session_id: "s" },
    { event: "tool_call", id: "agent", name: "Agent" },
    { event: "tool_result", id: "agent", output: "done" },
  ]);

  expect(root.cwd).toBeUndefined();
  expect(shape(root.items)).toEqual([["agent"]]);
});
