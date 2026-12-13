import { editRows, readEdit, rowStat, wroteWhole } from "@/lib/tool-edits";
import type { Agent, ToolCall } from "@/lib/transcript";

// The files an agent step edited, from its transcript's tool calls (its subagents' included), whichever harness's edit
// tool made them (`readEdit`): one entry per file, with the lines its edits added and removed, as the transcript's
// diff counts them. A write adds every line it wrote (what the file held before is not in the transcript); a Codex
// patch names its files with no text, so it counts an edit and no line. A failed call counts nowhere but in `failed`.
// No diff: the PR is where a change is reviewed.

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

/** `path` relative to `root` when it is under it, either slash. */
export function relativeTo(path: string, root: string | undefined): string {
  const normal = path.replaceAll("\\", "/");
  if (!root) return normal;
  const prefix = root.replaceAll("\\", "/").replace(/\/+$/, "") + "/";
  return normal.startsWith(prefix) ? normal.slice(prefix.length) : normal;
}

function* calls(agent: Agent): Generator<ToolCall> {
  for (const item of agent.items) {
    if (item.itemType === "work") yield* item.calls;
    if (item.itemType === "subagent") yield* calls(item.agent);
  }
}

export function filesEdited(root: Agent): FileEdit[] {
  const files = new Map<string, FileEdit>();
  for (const call of calls(root)) {
    for (const edited of readEdit(call) ?? []) {
      const path = relativeTo(edited.path, root.cwd);
      let file = files.get(path);
      if (!file) {
        file = { path, added: 0, removed: 0, edits: 0, failed: 0, written: false, callId: call.id };
        files.set(path, file);
      }
      if (call.result?.isError) {
        file.failed += 1;
        continue;
      }
      const { added, removed } = rowStat(editRows(edited.replacements ?? []));
      file.added += added;
      file.removed += removed;
      file.edits += 1;
      if (wroteWhole(edited)) file.written = true;
    }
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
