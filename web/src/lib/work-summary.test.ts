import { expect, test } from "vitest";

import type { ToolCall } from "@/lib/transcript";
import { workSummary } from "@/lib/work-summary";

function call(name: string, input: Record<string, unknown>): ToolCall {
  return {
    id: name,
    name,
    input,
    at: undefined,
    result: { text: "", isError: false, at: undefined },
  };
}

test("a folded line counts every harness's edits as edited files, a Codex patch each file it changed", () => {
  const calls = [
    call("Edit", { file_path: "a.py", old_string: "a", new_string: "b" }),
    call("edit", { path: "b.py", edits: [{ oldText: "x", newText: "y" }] }), // Pi's
    call("apply_patch", {
      changes: [
        { path: "c.py", kind: "update" },
        { path: "d.py", kind: "add" },
      ],
    }), // Codex's
    call("write", { path: "notes.md", content: "n" }), // Pi's
    call("Write", { file_path: "e.md", content: "e" }),
    call("bash", { command: "ls" }), // Pi's other tools are not edits
  ];

  expect(workSummary(calls)).toBe("Worked · edited 4 files · wrote 2 files · used 1 other tool");
});
