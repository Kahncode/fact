import type { DiffRow } from "@/lib/plan-changes";
import type { ToolCall } from "@/lib/transcript";

// A file edit read from a tool call, whichever harness made it (docs/spec/11-ui-and-notifications.md, Step output): the
// transcript shows it as a diff, Files edited counts its lines, a folded line counts it as an edited file. Each
// harness's edit tool names its arguments its own way:
// - Claude Code: `Edit` (`file_path`, `old_string`, `new_string`), `MultiEdit` (`file_path`, `edits` of those),
//   `Write` (`file_path`, `content`), `NotebookEdit` (`notebook_path`, `new_source`);
// - Pi: `edit` (`path`, `edits` of `oldText` and `newText`; older versions and some models send one `oldText` and
//   `newText` beside `path`, a single edit object, or `edits` as a JSON string), `write` (`path`, `content`);
// - Codex: `apply_patch` (`changes`, each a `path` and its `kind`: `add`, `update` or `delete`), which carries no text.
// A write replaces the file whole, and what it held before is not in the transcript: all its lines are added.

/** Text an edit replaced and what it put in its place; a write's `before` is empty. */
export interface Replacement {
  before: string;
  after: string;
}

export interface EditedFile {
  /** As the tool named it: absolute, or relative to the session's folder. */
  path: string;
  /** `edit`, `write` (replaced whole), or how a patch changed it: `add`, `update`, `delete`. */
  change: string;
  /** The texts replaced, in order; undefined when the tool sends none (Codex's `apply_patch`). */
  replacements: Replacement[] | undefined;
}

const WRITE = "write";

/** It replaced the file whole (a write). */
export function wroteWhole(file: EditedFile): boolean {
  return file.change === WRITE;
}

function text(value: unknown): string {
  return typeof value === "string" ? value : "";
}

function record(value: unknown): Record<string, unknown> | undefined {
  return typeof value === "object" && value !== null && !Array.isArray(value)
    ? (value as Record<string, unknown>)
    : undefined;
}

function one(path: string, change: string, replacements: Replacement[]): EditedFile[] {
  return path ? [{ path, change, replacements }] : [];
}

/** Claude Code's `MultiEdit` edits. */
function claudeEdits(value: unknown): Replacement[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((edit) => {
    const fields = record(edit);
    return fields ? [{ before: text(fields.old_string), after: text(fields.new_string) }] : [];
  });
}

/** Pi's `edit` edits, in each shape Pi itself accepts. */
function piEdits(input: Record<string, unknown>): Replacement[] {
  let edits: unknown = input.edits;
  if (typeof edits === "string") {
    try {
      edits = JSON.parse(edits);
    } catch {
      edits = undefined;
    }
  }
  const list = Array.isArray(edits) ? edits : record(edits) ? [edits] : [];
  const replacements = list.flatMap((edit) => {
    const fields = record(edit);
    return fields ? [{ before: text(fields.oldText), after: text(fields.newText) }] : [];
  });
  if (typeof input.oldText === "string" && typeof input.newText === "string")
    replacements.push({ before: input.oldText, after: input.newText });
  return replacements;
}

function patchFiles(value: unknown): EditedFile[] {
  if (!Array.isArray(value)) return [];
  return value.flatMap((change) => {
    const fields = record(change);
    const path = text(fields?.path);
    return path ? [{ path, change: text(fields?.kind) || "update", replacements: undefined }] : [];
  });
}

/** The files a tool call edits, or undefined when it is not an edit tool's call. */
export function readEdit(call: Pick<ToolCall, "name" | "input">): EditedFile[] | undefined {
  const input = call.input;
  switch (call.name) {
    case "Edit":
      return one(text(input.file_path), "edit", [
        { before: text(input.old_string), after: text(input.new_string) },
      ]);
    case "MultiEdit":
      return one(text(input.file_path), "edit", claudeEdits(input.edits));
    case "Write":
      return one(text(input.file_path), WRITE, [{ before: "", after: text(input.content) }]);
    case "NotebookEdit":
      return one(text(input.notebook_path), "edit", [
        { before: "", after: text(input.new_source) },
      ]);
    case "edit":
      return one(text(input.path), "edit", piEdits(input));
    case "write":
      return one(text(input.path), WRITE, [{ before: "", after: text(input.content) }]);
    case "apply_patch":
      return patchFiles(input.changes);
    default:
      return undefined;
  }
}

/** A text's lines, a final newline not starting another. */
export function lines(value: string): string[] {
  if (!value) return [];
  const all = value.split("\n");
  if (value.endsWith("\n")) all.pop();
  return all;
}

/** Past this many cells the middle of a replacement is shown removed, then added, unmatched. */
const MATCH_LIMIT = 1_000_000;

/** One replacement's rows: the lines both share kept, the others removed and added (longest common subsequence). */
function replacementRows({ before, after }: Replacement): DiffRow[] {
  const old = lines(before);
  const next = lines(after);
  let start = 0;
  while (start < old.length && start < next.length && old[start] === next[start]) start += 1;
  let end = 0;
  while (
    end < old.length - start &&
    end < next.length - start &&
    old[old.length - 1 - end] === next[next.length - 1 - end]
  )
    end += 1;
  const a = old.slice(start, old.length - end);
  const b = next.slice(start, next.length - end);
  const same = (line: string): DiffRow => ({ kind: "same", text: ` ${line}` });
  const del = (line: string): DiffRow => ({ kind: "del", text: `-${line}` });
  const add = (line: string): DiffRow => ({ kind: "add", text: `+${line}` });
  const middle: DiffRow[] = [];
  if (a.length * b.length > MATCH_LIMIT) {
    middle.push(...a.map(del), ...b.map(add));
  } else {
    // the longest common subsequence of a[i:] and b[j:], at i * width + j
    const width = b.length + 1;
    const common = new Uint32Array((a.length + 1) * width);
    const at = (i: number, j: number) => common[i * width + j] ?? 0;
    a.forEach((_, back) => {
      const i = a.length - 1 - back;
      b.forEach((_, backB) => {
        const j = b.length - 1 - backB;
        common[i * width + j] =
          a[i] === b[j] ? at(i + 1, j + 1) + 1 : Math.max(at(i + 1, j), at(i, j + 1));
      });
    });
    let i = 0;
    let j = 0;
    while (i < a.length || j < b.length) {
      const left = a[i];
      const right = b[j];
      if (left !== undefined && right !== undefined && left === right) {
        middle.push(same(left));
        i += 1;
        j += 1;
      } else if (left !== undefined && (right === undefined || at(i + 1, j) >= at(i, j + 1))) {
        middle.push(del(left)); // a removed line before the added one, as git shows them
        i += 1;
      } else if (right !== undefined) {
        middle.push(add(right));
        j += 1;
      }
    }
  }
  return [...old.slice(0, start).map(same), ...middle, ...old.slice(old.length - end).map(same)];
}

/** An edit's rows as `DiffBlock` shows them, a muted `⋯` between two replacements. */
export function editRows(replacements: readonly Replacement[]): DiffRow[] {
  return replacements.flatMap((replacement, index) => [
    ...(index > 0 ? [{ kind: "hunk" as const, text: "⋯" }] : []),
    ...replacementRows(replacement),
  ]);
}

/** How many lines the rows add and remove. */
export function rowStat(rows: readonly DiffRow[]): { added: number; removed: number } {
  return {
    added: rows.filter((row) => row.kind === "add").length,
    removed: rows.filter((row) => row.kind === "del").length,
  };
}
