import { fireEvent, screen, within } from "@testing-library/react";
import { expect, test } from "vitest";

import { StepOutput } from "@/components/output/step-output";
import { STEP } from "@/components/output/step-output.fixtures";
import { renderWithQuery } from "@/test/render";
import { serveOutput } from "@/test/output";
import { server } from "@/test/server";
import piEvents from "@/test/pi-edit-events.jsonl?raw";

// An edit call, whichever harness's edit tool made it, opens on its diff with `+N −M` after its label, its input one
// click away; a Codex patch lists its files.

function lines(events: Record<string, unknown>[]): string {
  return events.map((event) => JSON.stringify(event) + "\n").join("");
}

const SESSION = { event: "session", session_id: "s", cwd: "/workspace" };

function call(id: string, name: string, input: Record<string, unknown>) {
  return [
    { event: "tool_call", id, name, input },
    { event: "tool_result", id, output: "ok" },
  ];
}

async function openCalls(text: string, step = STEP) {
  server.use(serveOutput("transcript", [text]).handler, serveOutput("log", []).handler);
  renderWithQuery(<StepOutput step={step} />);
  fireEvent.click(await screen.findByRole("button", { name: /^Worked/ }));
  return screen.getByRole("group", { name: "Tool calls" });
}

/** Opens the call whose summary reads `label`, and gives its details. */
function openCall(calls: HTMLElement, label: RegExp): HTMLElement {
  const summary = Array.from(calls.querySelectorAll("summary")).find((element) =>
    label.test(element.textContent),
  );
  if (!summary) throw new Error(`no call ${String(label)}`);
  fireEvent.click(summary);
  const details = summary.closest("details");
  if (!details) throw new Error("no call");
  return details;
}

function diffLines(details: HTMLElement, path: string): (string | null)[] {
  const diff = within(details).getByRole("group", { name: `Diff of ${path}` });
  return Array.from(diff.querySelectorAll(".px-3")).map((row) => row.textContent);
}

test("an opened Edit, MultiEdit or Write shows its diff and +N −M, its input JSON a click away", async () => {
  const calls = await openCalls(
    lines([
      SESSION,
      ...call("e1", "Edit", {
        file_path: "/workspace/api/candidates.py",
        old_string: "def held(task):\n    if task.held:\n        return True\n",
        new_string: "def held(task):\n    if task.hold is not None:\n        return True\n",
      }),
      ...call("m1", "MultiEdit", {
        file_path: "/workspace/a.py",
        edits: [
          { old_string: "1", new_string: "2" },
          { old_string: "3\n4", new_string: "" },
        ],
      }),
      ...call("w1", "Write", { file_path: "/workspace/notes.md", content: "one\ntwo\n" }),
    ]),
  );
  expect(
    screen.getByRole("button", { name: "Worked · edited 2 files · wrote 1 file" }),
  ).toBeVisible();

  const edit = openCall(calls, /^Edit api\/candidates\.py/);
  expect(edit.querySelector("summary")).toHaveTextContent("Edit api/candidates.py +1 −1");
  // the lines both share kept as context
  expect(diffLines(edit, "api/candidates.py")).toEqual([
    " def held(task):",
    "-    if task.held:",
    "+    if task.hold is not None:",
    "         return True",
  ]);
  const input = within(edit).getByText("Input", { selector: "summary" });
  expect(input.closest("details")).not.toHaveAttribute("open");
  fireEvent.click(input);
  expect(within(edit).getByText(/"old_string": "def held/)).toBeInTheDocument();

  const multi = openCall(calls, /^MultiEdit a\.py/);
  expect(multi.querySelector("summary")).toHaveTextContent("MultiEdit a.py +1 −3");
  expect(diffLines(multi, "a.py")).toEqual(["-1", "+2", "⋯", "-3", "-4"]);

  const write = openCall(calls, /^Write notes\.md/);
  expect(write.querySelector("summary")).toHaveTextContent("Write notes.md +2 −0");
  expect(diffLines(write, "notes.md")).toEqual(["+one", "+two"]);
});

test("a Pi edit and write show their diffs the same way", async () => {
  const calls = await openCalls(piEvents, { ...STEP, harness: "pi" });

  const edit = openCall(calls, /^edit src\/widget\.py/);
  expect(edit.querySelector("summary")).toHaveTextContent("edit src/widget.py +2 −1");
  expect(diffLines(edit, "src/widget.py")).toEqual([
    " def widget():",
    "-    return 0",
    "+    x = 1",
    "+    return x",
  ]);
  expect(within(edit).getByText("Input", { selector: "summary" })).toBeInTheDocument();

  const write = openCall(calls, /^write notes\.md/);
  expect(write.querySelector("summary")).toHaveTextContent("write notes.md +2 −0");
  expect(diffLines(write, "notes.md")).toEqual(["+# Notes", "+The widget returns 1."]);
});

test("a Codex apply_patch lists its files and how each changed, with no diff", async () => {
  const calls = await openCalls(
    lines([
      SESSION,
      ...call("p1", "apply_patch", {
        changes: [
          { path: "/workspace/app/README.md", kind: "update" },
          { path: "/workspace/app/new.py", kind: "add" },
          { path: "/workspace/app/old.py", kind: "delete" },
        ],
      }),
    ]),
    { ...STEP, harness: "codex" },
  );

  const patch = openCall(calls, /^apply_patch 3 files/);
  expect(patch.querySelector("summary")).toHaveTextContent(/^apply_patch 3 files$/); // no count without text
  const files = within(patch).getByRole("list", { name: "Files changed" });
  expect(
    within(files)
      .getAllByRole("listitem")
      .map((item) => item.textContent),
  ).toEqual(["app/README.mdchanged", "app/new.pynew", "app/old.pydeleted"]);
  expect(within(patch).queryByRole("group", { name: /^Diff of/ })).not.toBeInTheDocument();
  expect(within(patch).getByText("Input", { selector: "summary" })).toBeInTheDocument();
});
