import { expect, test } from "vitest";

import { filesEdited, findCall, parseChanges, type FileChange } from "@/lib/files-edited";
import type { Agent, ToolCall } from "@/lib/transcript";

function call(id: string, name: string, input: Record<string, unknown>): ToolCall {
  return { id, name, input, at: undefined, result: { text: "", isError: false, at: undefined } };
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

function change(repo: string, path: string): FileChange {
  return { repo, path, status: "M", added: 1, removed: 0, diff: "" };
}

test("a changes.json reads as its files; one that does not parse as none", () => {
  const json = JSON.stringify({
    files: [
      { repo: "a/b", path: "x.py", status: "A", added: 3, removed: 0, diff: "+x" },
      { nope: 1 },
    ],
  });

  expect(parseChanges(json)).toEqual([
    { repo: "a/b", path: "x.py", status: "A", added: 3, removed: 0, diff: "+x" },
  ]);
  expect(parseChanges("not json")).toEqual([]);
});

test("each file links to the first edit call that touched it, whichever harness's tool, a subagent's included", () => {
  const sub = agent("toolu_sub", [
    call("pi", "edit", { path: "manual/guide.md", oldText: "a", newText: "b" }),
  ]);
  const root = agent(
    "",
    [
      call("sh", "Bash", { command: "sed -i s/a/b/ /workspace/widget/src/a.py" }),
      call("cx", "apply_patch", {
        changes: [{ path: "/workspace/widget/src/a.py", kind: "update" }],
      }),
      call("cc", "Edit", {
        file_path: "/workspace/widget/src/a.py",
        old_string: "a",
        new_string: "b",
      }),
      call("w", "Write", { file_path: "/workspace/other/README.md", content: "x" }),
      call("r", "Read", { file_path: "/workspace/widget/src/b.py" }),
    ],
    [{ itemType: "subagent", key: "s", agent: sub }],
  );
  const changes = [
    change("acme/widget", "src/a.py"),
    change("acme/widget", "src/b.py"), // read, and changed by a shell command alone
    change("acme/manual", "guide.md"),
    change("acme/widget", "README.md"), // another repository's README was written, not this one's
    change("acme/other", "README.md"),
  ];

  expect(filesEdited(changes, root).map((file) => [file.repo, file.path, file.callId])).toEqual([
    ["acme/widget", "src/a.py", "cx"],
    ["acme/widget", "src/b.py", undefined],
    ["acme/manual", "guide.md", "pi"],
    ["acme/widget", "README.md", undefined],
    ["acme/other", "README.md", "w"],
  ]);
  expect(findCall(root, "pi")).toEqual({ path: ["toolu_sub"], index: 0, key: "w-toolu_sub" });
});
