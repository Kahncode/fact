import type { Agent, ToolCall } from "@/lib/transcript";

// The files an agent step edited, from its transcript's tool calls (its subagents' included): one entry per file,
// with the lines its edits added and removed. An Edit counts its old text as removed and its new text as added; a
// Write adds every line it wrote (what the file held before is not in the transcript). A failed call counts nowhere
// but in `failed`. No diff: the PR is where a change is reviewed.

export const EDIT_TOOLS = new Set(["Edit", "MultiEdit", "Write", "NotebookEdit"]);

export interface FileEdit {
  /** Relative to the workspace when under it. */
  path: string;
  added: number;
  removed: number;
  /** Calls that changed it (a MultiEdit is one). */
  edits: number;
  failed: number;
  /** A Write replaced it whole at least once. */
  written: boolean;
  /** The first call that touched it, to find in the transcript. */
  callId: string;
}

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

/** Lines in a text, a final newline not starting another. */
export function lineCount(value: string): number {
  if (!value) return 0;
  const lines = value.split("\n").length;
  return value.endsWith("\n") ? lines - 1 : lines;
}

function counts(call: ToolCall): [added: number, removed: number] {
  const input = call.input;
  switch (call.name) {
    case "Edit":
      return [lineCount(text(input.new_string)), lineCount(text(input.old_string))];
    case "MultiEdit": {
      const edits = Array.isArray(input.edits) ? (input.edits as Record<string, unknown>[]) : [];
      return edits.reduce<[number, number]>(
        ([a, r], edit) => [
          a + lineCount(text(edit.new_string)),
          r + lineCount(text(edit.old_string)),
        ],
        [0, 0],
      );
    }
    case "Write":
      return [lineCount(text(input.content)), 0];
    default: // NotebookEdit: the cell's new source
      return [lineCount(text(input.new_source)), 0];
  }
}

/** `path` relative to `root` when it is under it, either slash. */
export function relativeTo(path: string, root: string | undefined): string {
  const normal = path.replaceAll("\\", "/");
  if (!root) return normal;
  const prefix = root.replaceAll("\\", "/").replace(/\/+$/, "") + "/";
  return normal.startsWith(prefix) ? normal.slice(prefix.length) : normal;
}

function* editCalls(agent: Agent): Generator<ToolCall> {
  for (const item of agent.items) {
    if (item.itemType === "work")
      for (const call of item.calls) if (EDIT_TOOLS.has(call.name)) yield call;
    if (item.itemType === "subagent") yield* editCalls(item.agent);
  }
}

export function filesEdited(root: Agent): FileEdit[] {
  const files = new Map<string, FileEdit>();
  for (const call of editCalls(root)) {
    const raw = text(call.input.file_path) || text(call.input.notebook_path);
    if (!raw) continue;
    const path = relativeTo(raw, root.cwd);
    let file = files.get(path);
    if (!file) {
      file = { path, added: 0, removed: 0, edits: 0, failed: 0, written: false, callId: call.id };
      files.set(path, file);
    }
    if (call.result?.isError) {
      file.failed += 1;
      continue;
    }
    const [added, removed] = counts(call);
    file.added += added;
    file.removed += removed;
    file.edits += 1;
    if (call.name === "Write") file.written = true;
  }
  return [...files.values()];
}

export interface CallPlace {
  /** The subagents to open, outermost first, to show the agent that made the call. */
  path: string[];
  /** The work row holding it in that agent's items. */
  index: number;
  key: string;
}

/** Where a tool call is in the transcript, or undefined. */
export function findCall(agent: Agent, callId: string, path: string[] = []): CallPlace | undefined {
  for (const [index, item] of agent.items.entries()) {
    if (item.itemType === "work" && item.calls.some((call) => call.id === callId))
      return { path, index, key: item.key };
    if (item.itemType === "subagent") {
      const found = findCall(item.agent, callId, [...path, item.agent.id]);
      if (found) return found;
    }
  }
  return undefined;
}
