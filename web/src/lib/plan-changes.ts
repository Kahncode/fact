import type { Schemas } from "@/api/client";

// What a planning session's work branch changes against the default branch (docs/spec/planning-sessions.md, Spec and
// backlog edits stay in the session until its commit): each planning checkpoint records every file with its diff
// (`outputs.changes`, `fact.worker.plan_changes`), the whole of the branch's change each time. The Spec tab shows the
// latest; the conversation notes what each checkpoint changed.

export interface FileChange {
  repo: string;
  path: string;
  /** `A`, `M` or `D`, as git names it. */
  status: string;
  diff: string;
}

/** One line of a file's diff as the Spec tab shows it; git's file headers are left out. */
export interface DiffRow {
  kind: "add" | "del" | "hunk" | "same";
  text: string;
}

function isChange(value: unknown): value is FileChange {
  if (typeof value !== "object" || value === null) return false;
  const change = value as Record<string, unknown>;
  return typeof change.repo === "string" && typeof change.path === "string";
}

function changesOf(step: Schemas["StepOut"]): FileChange[] | undefined {
  const changes = step.outputs?.changes;
  if (!Array.isArray(changes)) return undefined;
  return changes.filter(isChange).map((change) => ({
    repo: change.repo,
    path: change.path,
    status: typeof change.status === "string" ? change.status : "M",
    diff: typeof change.diff === "string" ? change.diff : "",
  }));
}

/** Every checkpoint of the run that recorded its changes, oldest first, with when it ended. */
export function checkpointChanges(
  run: Schemas["RunDetail"] | undefined,
): { at: string; changes: FileChange[] }[] {
  return (run?.steps ?? []).flatMap((step) => {
    const changes = step.stage_id === "checkpoint" ? changesOf(step) : undefined;
    if (!changes) return [];
    return [{ at: step.ended_at ?? step.started_at ?? run?.created_at ?? "", changes }];
  });
}

/** What the session's work branch changes now: its latest checkpoint's changes; none before the first. */
export function latestChanges(run: Schemas["RunDetail"] | undefined): FileChange[] {
  return checkpointChanges(run).at(-1)?.changes ?? [];
}

/** The diff's rows, without git's headers (`diff --git`, `index`, `---`, `+++`). */
export function diffRows(diff: string): DiffRow[] {
  const rows: DiffRow[] = [];
  let inHunk = false;
  for (const line of diff.split("\n")) {
    if (line.startsWith("@@")) {
      inHunk = true;
      rows.push({ kind: "hunk", text: line });
    } else if (!inHunk) {
      continue; // the file's headers
    } else if (line.startsWith("+")) {
      rows.push({ kind: "add", text: line });
    } else if (line.startsWith("-")) {
      rows.push({ kind: "del", text: line });
    } else if (line.startsWith("\\")) {
      continue; // "\ No newline at end of file"
    } else {
      rows.push({ kind: "same", text: line });
    }
  }
  while (rows.at(-1)?.kind === "same" && rows.at(-1)?.text === "") rows.pop();
  return rows;
}

/** How many lines the diff adds and removes. */
export function diffStat(diff: string): { added: number; removed: number } {
  const rows = diffRows(diff);
  return {
    added: rows.filter((row) => row.kind === "add").length,
    removed: rows.filter((row) => row.kind === "del").length,
  };
}

/** `+14 −2`, as the mockup's tag reads. */
export function statLabel({ added, removed }: { added: number; removed: number }): string {
  return `+${String(added)} −${String(removed)}`;
}

/** The files a checkpoint changed against the one before it: new, gone, or with another diff. */
export function changedSince(before: FileChange[], after: FileChange[]): FileChange[] {
  const earlier = new Map(before.map((change) => [`${change.repo}:${change.path}`, change.diff]));
  return after.filter((change) => earlier.get(`${change.repo}:${change.path}`) !== change.diff);
}
