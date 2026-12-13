import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { artifactTextQuery } from "@/api/run-queries";
import type { Agent, ToolCall } from "@/lib/transcript";

// The files a writing step changed, from git (docs/spec/11-ui-and-notifications.md, Step output): its end checkpoint
// records what the step's commits changed since its start as the artifact `changes.json` (`StepOut.changes_ref`,
// `fact.worker.step_changes`), each file with its status, lines added and removed and diff, whatever tool or command
// changed it, so a Claude Code, a Codex and a Pi step that made the same change show the same rows. A file an edit
// tool call in the transcript touched links to that call.

export interface FileChange {
  /** The repository's full name. */
  repo: string;
  /** Relative to its repository. */
  path: string;
  /** `A`, `M` or `D`, as git names it. */
  status: string;
  added: number;
  removed: number;
  diff: string;
}

export interface FileEdit extends FileChange {
  /** The first transcript call that edited it, to open there; undefined when none did (a shell command). */
  callId: string | undefined;
}

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function count(value: unknown): number {
  return typeof value === "number" && Number.isFinite(value) ? value : 0;
}

/** The files of a `changes.json`; none when it does not parse. */
export function parseChanges(json: string): FileChange[] {
  let data: unknown;
  try {
    data = JSON.parse(json);
  } catch {
    return [];
  }
  const files = (data as { files?: unknown } | null)?.files;
  if (!Array.isArray(files)) return [];
  return files.flatMap((value: unknown) => {
    if (typeof value !== "object" || value === null) return [];
    const file = value as Record<string, unknown>;
    if (!text(file.path)) return [];
    return [
      {
        repo: text(file.repo),
        path: text(file.path),
        status: text(file.status) || "M",
        added: count(file.added),
        removed: count(file.removed),
        diff: text(file.diff),
      },
    ];
  });
}

/** The step's changed files, once its `changes.json` is read; empty for a step that changed nothing. */
export function useStepChanges(step: Schemas["StepOut"]): FileChange[] {
  const key = step.changes_ref;
  const { data } = useQuery({
    ...artifactTextQuery(key ?? ""),
    enabled: key !== null,
    retry: false,
    select: parseChanges,
  });
  return key === null ? [] : (data ?? []);
}

/** `path` relative to `root` when it is under it, either slash. */
export function relativeTo(path: string, root: string | undefined): string {
  const normal = path.replaceAll("\\", "/");
  if (!root) return normal;
  const prefix = root.replaceAll("\\", "/").replace(/\/+$/, "") + "/";
  return normal.startsWith(prefix) ? normal.slice(prefix.length) : normal;
}

/** The paths an edit tool call names: Claude Code's Edit, MultiEdit, Write and NotebookEdit, Codex's apply_patch, Pi's edit and write. */
export function editedPaths(call: ToolCall): string[] {
  const input = call.input;
  switch (call.name) {
    case "Edit":
    case "MultiEdit":
    case "Write":
      return [text(input.file_path)].filter(Boolean);
    case "NotebookEdit":
      return [text(input.notebook_path)].filter(Boolean);
    case "apply_patch": {
      const changes = Array.isArray(input.changes) ? (input.changes as unknown[]) : [];
      return changes
        .map((change) => text((change as Record<string, unknown> | null)?.path))
        .filter(Boolean);
    }
    case "edit":
    case "write":
      return [text(input.path)].filter(Boolean);
    default:
      return [];
  }
}

/** Every path an edit call touched (relative to the session's root), with the first call that did, subagents' included. */
function editCalls(root: Agent): [path: string, callId: string][] {
  const found: [string, string][] = [];
  const visit = (agent: Agent) => {
    for (const item of agent.items) {
      if (item.itemType === "work")
        for (const call of item.calls)
          for (const path of editedPaths(call)) found.push([relativeTo(path, root.cwd), call.id]);
      if (item.itemType === "subagent") visit(item.agent);
    }
  };
  visit(root);
  return found;
}

/**
 * Each changed file with the first edit call that touched it. The session runs at the workspace's root, where each
 * repository is a folder named after it (`<name>/<path>`), or in the repository itself (`<path>`); a session that named
 * no root leaves the path whole, matched by its end.
 */
export function filesEdited(changes: FileChange[], root: Agent): FileEdit[] {
  const calls = editCalls(root);
  return changes.map((change) => {
    const inFolder = `${change.repo.split("/").at(-1) ?? ""}/${change.path}`;
    const found = calls.find(
      ([path]) => path === inFolder || path === change.path || path.endsWith(`/${inFolder}`),
    );
    return { ...change, callId: found?.[1] };
  });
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
