import { expect, test } from "vitest";

import { filesEdited, findCall } from "@/lib/files-edited";
import type { Agent, ToolCall } from "@/lib/transcript";

function call(id: string, name: string, input: Record<string, unknown>, isError = false): ToolCall {
  return { id, name, input, at: undefined, result: { text: "", isError, at: undefined } };
}

function agent(id: string, calls: ToolCall[], items: Agent["items"] = []): Agent {
  return {
    id,
    name: id || "Main",
    task: "",
    call: undefined,
    items: [{ itemType: "work", key: `w-${id}`, calls }, ...items],
    cwd: "/workspace",
  };
}

test("each file sums its edits' lines, a write adds all it wrote, and a failed call counts nowhere", () => {
  const sub = agent("toolu_sub", [
    call("e3", "Edit", {
      file_path: "/workspace/fact/a.py",
      old_string: "x\ny\n",
      new_string: "z",
    }),
  ]);
  const root = agent(
    "",
    [
      call("e1", "Edit", {
        file_path: "/workspace/fact/a.py",
        old_string: "a",
        new_string: "b\nc\n",
      }),
      call("m1", "MultiEdit", {
        file_path: "/workspace/fact/a.py",
        edits: [
          { old_string: "1", new_string: "2" },
          { old_string: "3\n4", new_string: "" },
        ],
      }),
      call("w1", "Write", { file_path: "/workspace/fact/new.md", content: "one\ntwo\nthree\n" }),
      call("e2", "Edit", { file_path: "/elsewhere/b.py", old_string: "p", new_string: "q" }, true),
      call("r1", "Read", { file_path: "/workspace/fact/c.py" }),
    ],
    [{ itemType: "subagent", key: "s", agent: sub }],
  );

  expect(filesEdited(root)).toEqual([
    { path: "fact/a.py", added: 4, removed: 6, edits: 3, failed: 0, written: false, callId: "e1" },
    { path: "fact/new.md", added: 3, removed: 0, edits: 1, failed: 0, written: true, callId: "w1" },
    {
      path: "/elsewhere/b.py",
      added: 0,
      removed: 0,
      edits: 0,
      failed: 1,
      written: false,
      callId: "e2",
    },
  ]);
  expect(findCall(root, "e3")).toEqual({ path: ["toolu_sub"], index: 0, key: "w-toolu_sub" });
});
