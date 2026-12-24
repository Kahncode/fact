import { CopyBox } from "@/components/ui/copy-button";
import { DiffBlock } from "@/components/plan/spec-changes";
import {
  HIGHLIGHT,
  useScrollIntoView,
  type Highlight,
  type Mark,
} from "@/components/output/transcript-highlight";
import type { ToolCall } from "@/lib/transcript";
import { failed as callFailed } from "@/lib/transcript-places";
import { editRows, readEdit, rowStat, type EditedFile } from "@/lib/tool-edits";
import { relativeTo } from "@/lib/files-edited";
import { callLabel, workSummary } from "@/lib/work-summary";
import { cn } from "@/lib/utils";

// A transcript's folded work row and its tool calls (`transcript-items.tsx` says how they show).

/**
 * A call's input or result. `capped`: a result may be a whole file, so it scrolls past most of the window; an input
 * shows whole. On a narrow window a long line scrolls sideways in its own box.
 */
function Block({
  label,
  text,
  capped,
  mark,
}: {
  label: string;
  text: string;
  capped: boolean;
  mark: Mark;
}) {
  if (!text) return null;
  return (
    <div className="flex flex-col gap-0.5">
      <span className="text-xs text-muted-foreground">{label}</span>
      <CopyBox
        text={text}
        label={`Copy ${label.toLowerCase()}`}
        className="rounded-md bg-paper-sunken"
        scroll={capped ? "max-h-[60vh]" : undefined}
      >
        <pre className="p-2 font-mono text-xs break-words whitespace-pre-wrap max-lg:overflow-x-auto max-lg:whitespace-pre">
          {mark ? mark(text) : text}
        </pre>
      </CopyBox>
    </div>
  );
}

const PATCH_CHANGES: Record<string, string> = { add: "new", delete: "deleted", update: "changed" };

/** `+N −M`, the added count green and the removed one red. */
function EditStat({ added, removed }: { added: number; removed: number }) {
  return (
    <span aria-label={`${String(added)} lines added, ${String(removed)} removed`}>
      {" "}
      <span className="text-status-passed">+{added}</span>{" "}
      <span className="text-status-failed">−{removed}</span>
    </span>
  );
}

/** What an edit call changed: its diff, or a patch's files with how each changed. */
function EditBody({ files, cwd }: { files: EditedFile[]; cwd: string | undefined }) {
  const patched = files.filter((file) => file.replacements === undefined);
  return (
    <>
      {files.map((file) =>
        file.replacements === undefined ? null : (
          <div
            key={file.path}
            aria-label={`Diff of ${relativeTo(file.path, cwd)}`}
            role="group"
            className="overflow-hidden rounded-md bg-paper-sunken"
          >
            <DiffBlock code rows={editRows(file.replacements)} />
          </div>
        ),
      )}
      {patched.length > 0 && (
        <ul
          aria-label="Files changed"
          className="flex flex-col gap-0.5 rounded-md bg-paper-sunken px-3 py-2 font-mono text-xs"
        >
          {patched.map((file) => (
            <li key={file.path} className="flex gap-2">
              <span className="min-w-0 wrap-anywhere">{relativeTo(file.path, cwd)}</span>
              <span className="text-muted-foreground">
                {PATCH_CHANGES[file.change] ?? file.change}
              </span>
            </li>
          ))}
        </ul>
      )}
    </>
  );
}

/** A tool call; open or not is kept by the transcript, as a row out of view is unmounted. */
export function CallRow({
  call,
  cwd,
  open,
  onOpenChange,
  highlight,
  mark,
}: {
  call: ToolCall;
  cwd: string | undefined;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  highlight: Highlight | undefined;
  mark: Mark;
}) {
  const failed = callFailed(call);
  const ref = useScrollIntoView<HTMLDetailsElement>(highlight);
  const label = callLabel(call, cwd);
  const files = readEdit(call);
  const texts = files?.flatMap((file) => file.replacements ?? []) ?? [];
  const stat = files && texts.length > 0 ? rowStat(editRows(texts)) : undefined;
  const input = (
    <Block label="Input" text={JSON.stringify(call.input, null, 2)} capped={false} mark={mark} />
  );
  return (
    <details
      ref={ref}
      open={open}
      onToggle={(event) => {
        if (event.currentTarget.open !== open) onOpenChange(event.currentTarget.open);
      }}
      data-call={call.id}
      data-highlight={highlight?.tone}
      className={cn(
        "group rounded-md border border-transparent px-2 py-1 open:border-border open:bg-card",
        highlight && HIGHLIGHT[highlight.tone],
      )}
    >
      <summary className="cursor-pointer truncate font-mono text-xs">
        <span className={cn(failed && "rounded-sm bg-status-failed/12 px-1 text-status-failed")}>
          {mark ? mark(label) : label}
          {failed && " · failed"}
        </span>
        {stat && <EditStat {...stat} />}
        {call.background && !failed && (
          <span className="text-muted-foreground"> · background, {call.background.status}</span>
        )}
        {!call.result && <span className="text-muted-foreground"> · running</span>}
      </summary>
      <div className="flex flex-col gap-2 py-2">
        {files ? (
          <>
            <EditBody files={files} cwd={cwd} />
            {/* a search shows its matches in the input, so it opens it */}
            <details key={mark ? "search" : "plain"} open={mark !== undefined}>
              <summary className="cursor-pointer text-xs text-muted-foreground">Input</summary>
              <div className="pt-1">{input}</div>
            </details>
          </>
        ) : (
          input
        )}
        <Block
          label={failed ? "Error" : "Result"}
          text={call.result?.text ?? ""}
          capped
          mark={mark}
        />
      </div>
    </details>
  );
}

/** Folded tool activity; open or not is kept by the transcript, as a row out of view is unmounted. */
export function WorkRow({
  calls,
  cwd,
  open,
  onToggle,
  openCalls,
  onCallOpen,
  highlighted,
  mark,
}: {
  calls: ToolCall[];
  /** The session's folder, which an edit's path shows relative to. */
  cwd?: string | undefined;
  open: boolean;
  onToggle: () => void;
  /** The open tool calls, by id. */
  openCalls: ReadonlySet<string>;
  onCallOpen: (id: string, open: boolean) => void;
  /** A call moved to, by id, and how it shows. */
  highlighted?: { call: string; highlight: Highlight } | undefined;
  mark?: Mark;
}) {
  const failures = calls.filter(callFailed).length;
  return (
    <div
      className={cn("my-1 rounded-md border border-transparent", open && "border-border bg-card")}
    >
      <button
        type="button"
        aria-expanded={open}
        onClick={onToggle}
        className="flex w-full items-center gap-2 rounded-md px-2 py-1 text-left font-mono text-xs text-muted-foreground transition-colors hover:bg-accent focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
      >
        <span aria-hidden="true">{open ? "▾" : "▸"}</span>
        <span>
          {workSummary(calls)}
          {failures > 0 && (
            <>
              {" · "}
              <span className="font-semibold text-status-failed">
                <span aria-hidden="true">● </span>
                {failures} failed
              </span>
            </>
          )}
        </span>
      </button>
      {open && (
        <div role="group" aria-label="Tool calls" className="mb-1 ml-6 flex flex-col border-l pl-2">
          {calls.map((call) => (
            <CallRow
              key={call.id}
              call={call}
              cwd={cwd}
              open={openCalls.has(call.id)}
              onOpenChange={(next) => {
                onCallOpen(call.id, next);
              }}
              highlight={highlighted?.call === call.id ? highlighted.highlight : undefined}
              mark={mark}
            />
          ))}
        </div>
      )}
    </div>
  );
}
