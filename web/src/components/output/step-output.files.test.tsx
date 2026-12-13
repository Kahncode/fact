import { fireEvent, screen, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { expect, test } from "vitest";

import type { Schemas } from "@/api/client";
import { StepOutput } from "@/components/output/step-output";
import { STEP, tabNames } from "@/components/output/step-output.fixtures";
import { renderWithQuery } from "@/test/render";
import { serveOutput } from "@/test/output";
import { server } from "@/test/server";

// Files edited reads what the step changed in git, its `changes.json`: the same rows whatever harness ran it, a file
// an edit call touched linking to that call, one changed by a shell command alone listed all the same.

const CHANGES = "runs/r1/implement/1/changes.json";
const DIFF = ["@@ -1 +1,2 @@", "-return 0", "+x = 1", "+return x"].join("\n");
const FILES = [
  { repo: "acme/widget", path: "src/widget.py", status: "M", added: 2, removed: 1, diff: DIFF },
  {
    repo: "acme/widget",
    path: "README.md",
    status: "A",
    added: 3,
    removed: 0,
    diff: "@@ -0,0 +1 @@\n+hi",
  },
];

// each harness's edit of src/widget.py, as its adapter writes the call; README.md was written through Bash alone
const EDITS: Record<string, { name: string; input: Record<string, unknown> }> = {
  "claude-code": {
    name: "Edit",
    input: { file_path: "/workspace/widget/src/widget.py", old_string: "a", new_string: "b" },
  },
  codex: {
    name: "apply_patch",
    input: { changes: [{ path: "/workspace/widget/src/widget.py", kind: "update" }] },
  },
  pi: { name: "edit", input: { path: "widget/src/widget.py", oldText: "a", newText: "b" } },
};

function transcript(harness: string): string {
  const edit = EDITS[harness];
  return [
    { event: "session", session_id: "s", cwd: "/workspace" },
    { event: "tool_call", id: "call_edit", ...edit },
    {
      event: "tool_call",
      id: "call_sh",
      name: "Bash",
      input: { command: "printf 'hi' > README.md" },
    },
    { event: "tool_result", id: "call_edit", output: "ok" },
    { event: "tool_result", id: "call_sh", output: "" },
    { event: "message", role: "assistant", text: "Done." },
  ]
    .map((event) => JSON.stringify(event) + "\n")
    .join("");
}

function show(step: Schemas["StepOut"], files: unknown[] = FILES, harness = "claude-code") {
  server.use(
    serveOutput("transcript", [transcript(harness)]).handler,
    serveOutput("log", []).handler,
    http.get(`/api/v1/artifacts/${CHANGES}`, () => HttpResponse.json({ files })),
  );
  return renderWithQuery(<StepOutput step={step} />);
}

async function rows(): Promise<string[]> {
  fireEvent.click(await screen.findByRole("tab", { name: "Files edited" }));
  const list = screen.getByRole("list", { name: "Files edited" });
  return within(list)
    .getAllByRole("listitem")
    .map((row) => row.textContent);
}

test("a Claude Code, a Codex and a Pi step that made the same change show the same rows", async () => {
  const shown: string[][] = [];
  for (const harness of ["claude-code", "codex", "pi"]) {
    const view = show({ ...STEP, harness, changes_ref: CHANGES }, FILES, harness);
    shown.push(await rows());
    // the edit call's file links to it, the file a shell command wrote does not
    expect(screen.getByRole("button", { name: "Transcript" })).toBeInTheDocument();
    view.unmount();
  }

  expect(shown[0]).toEqual(["src/widget.py+2−1Transcript", "README.mdnew+3−0"]);
  expect(shown[1]).toEqual(shown[0]);
  expect(shown[2]).toEqual(shown[0]);
});

test("a row opens to its diff, and its link opens the call in the transcript", async () => {
  show({ ...STEP, changes_ref: CHANGES });
  await rows();
  expect(screen.getByText("2 files · +5 −1 lines")).toBeInTheDocument();

  fireEvent.click(screen.getByRole("button", { name: /^src\/widget\.py/ }));
  expect(screen.getByLabelText("Diff of src/widget.py")).toHaveTextContent(
    "-return 0+x = 1+return x",
  );

  fireEvent.click(screen.getByRole("button", { name: "Transcript" }));
  expect(screen.getByRole("tab", { name: "Transcript" })).toHaveAttribute("aria-selected", "true");
  const calls = await screen.findByRole("group", { name: "Tool calls" });
  expect(within(calls).getByText("Edit: /workspace/widget/src/widget.py")).toBeInTheDocument();
});

test("each row names its repository when the step changed several", async () => {
  const files = [FILES[0], { ...FILES[0], repo: "acme/docs", path: "index.md" }];
  show({ ...STEP, changes_ref: CHANGES }, files);

  expect(await rows()).toEqual([
    "src/widget.py" + "acme/widget+2−1Transcript",
    "index.mdacme/docs+2−1",
  ]);
});

test("a step that changed nothing has no Files edited tab", async () => {
  show({ ...STEP, changes_ref: null });

  expect(await screen.findByText("Done.")).toBeInTheDocument();
  expect(tabNames()).not.toContain("Files edited");
});

test("a writing Script step shows the files it changed too", async () => {
  const script = {
    ...STEP,
    executor: "script",
    harness: null,
    transcript_ref: null,
    changes_ref: CHANGES,
  };
  show(script);

  expect(await rows()).toEqual(["src/widget.py+2−1", "README.mdnew+3−0"]);
});
