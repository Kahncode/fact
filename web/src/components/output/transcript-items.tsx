import { Fragment, type ReactNode, useEffect, useRef, useState } from "react";

import { CompactNumber } from "@/components/compact-number";
import { LinkifiedText } from "@/components/linkified-text";
import {
  FieldList,
  FieldsSwitch,
  JsonBlock,
  type FieldsView,
} from "@/components/output/fields-view";
import { DiffBlock } from "@/components/plan/spec-changes";
import { CopyBox } from "@/components/ui/copy-button";
import { Heading } from "@/components/ui/heading";
import { CARD } from "@/components/ui/surface";
import { formatDuration, formatUsd } from "@/lib/format";
import type { Agent, Answer, ToolCall } from "@/lib/transcript";
import { failed } from "@/lib/transcript-places";
import { editRows, readEdit, rowStat, type EditedFile } from "@/lib/tool-edits";
import { relativeTo } from "@/lib/files-edited";
import { agentSeconds, agentStatus, callLabel, workSummary } from "@/lib/work-summary";
import { cn } from "@/lib/utils";
import type { Status } from "@/lib/status";
import { StatusDot } from "@/components/ui/status-dot";

// The rows of a transcript: an agent's message in full, a folded work row (a Disclosure line: mono 12 px, the card
// fill and a border once open), a subagent's one line, the answer card. Each row of a pane sits beside its number in
// a gutter (`NumberedRow`). Errors are never hidden: a failed call is red on the failed tint, a folded line counts its
// failed calls, a subagent line the errors its transcript holds. A row or call the error stepper or a search moved
// to is highlighted and brought to the middle of the pane (`Highlight`). An edit call (any harness's edit tool,
// `readEdit`) opens on its diff, whole, with `+N −M` after its label, its input one click away; a Codex patch, which
// carries no text, lists its files and how each changed.

/** A row or call moved to: by the error stepper (`error`, for a moment) or a search (`match`, while it is current).
 * Each move is a new object, so moving to the same place again brings it back into view. */
export interface Highlight {
  tone: "error" | "match";
}

const HIGHLIGHT = {
  error: "ring-2 ring-status-failed/60 bg-status-failed/10",
  match: "ring-2 ring-status-waiting",
} as const;

/** The moves already brought into view: a row the list unmounts and mounts again (scrolled out of its overscan and
 * back, or its pane shown again) keeps its highlight, and must not pull the view back to it. */
const scrolled = new WeakSet<Highlight>();

/** Brings the element to the middle of its pane once per move that highlights it. */
function useScrollIntoView<T extends HTMLElement>(highlight: Highlight | undefined) {
  const ref = useRef<T>(null);
  useEffect(() => {
    const element = ref.current;
    if (!highlight || !element || scrolled.has(highlight)) return;
    scrolled.add(highlight);
    // jsdom has no scrolling
    if (typeof element.scrollIntoView === "function") element.scrollIntoView({ block: "center" });
  }, [highlight]);
  return ref;
}

/** A search's matches marked in `text`, or the text alone without a search. */
export type Mark = ((text: string) => ReactNode) | undefined;

/** A pane's top-level row beside its number (mono 11, muted, right-aligned, 28 px); a row with none leaves it blank. */
export function NumberedRow({
  number,
  highlight,
  children,
}: {
  number: number | undefined;
  highlight?: Highlight | undefined;
  children: ReactNode;
}) {
  const ref = useScrollIntoView<HTMLDivElement>(highlight);
  return (
    <div className="flex items-baseline gap-2.5">
      <span
        aria-hidden="true"
        className="w-7 shrink-0 text-right font-mono text-[11px] text-muted-foreground tabular-nums select-none"
      >
        {number}
      </span>
      <div
        ref={ref}
        data-highlight={highlight?.tone}
        className={cn(
          "min-w-0 flex-1 rounded-md",
          // the ring a little off the text, which stays where it was
          highlight && ["-mx-1 px-1", HIGHLIGHT[highlight.tone]],
        )}
      >
        {children}
      </div>
    </div>
  );
}

export function TextRow({
  role,
  text,
  mark,
}: {
  role: "agent" | "user";
  text: string;
  mark?: Mark;
}) {
  return (
    <div
      className={cn(
        "reading py-2 text-sm leading-relaxed break-words whitespace-pre-wrap",
        role === "user" && "border-l-2 pl-3 text-muted-foreground",
      )}
    >
      <LinkifiedText text={text} mark={mark} />
    </div>
  );
}

/** `capped`: a result may be a whole file, so it scrolls past most of the window; an input shows whole. */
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
        <pre className="p-2 font-mono text-xs break-words whitespace-pre-wrap">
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
            <DiffBlock rows={editRows(file.replacements)} />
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
function CallRow({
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
  const failed = call.result?.isError === true;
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
  const failures = calls.filter(failed).length;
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

const AGENT_STATUS = {
  running: "running",
  failed: "failed",
  done: "passed",
} as const satisfies Record<string, Status>;

export function SubagentLine({
  agent,
  open,
  onOpen,
  errors,
}: {
  agent: Agent;
  open: boolean;
  onOpen: () => void;
  /** The errors its transcript holds (its own subagents' included). */
  errors: number;
}) {
  const status = agentStatus(agent);
  const seconds = agentSeconds(agent);
  return (
    <div className="py-1">
      <button
        type="button"
        aria-pressed={open}
        onClick={onOpen}
        className={cn(
          "flex w-full items-center gap-2 rounded-md border px-2 py-1.5 text-left text-sm transition-colors hover:bg-accent focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
          open && "border-sage-ink bg-sage-soft hover:bg-sage-soft",
        )}
      >
        <StatusDot status={AGENT_STATUS[status]} size={8} pulse={status === "running"} />
        <span className="font-semibold">{agent.name}</span>
        <span className="min-w-0 flex-1 truncate">{agent.task}</span>
        {errors > 0 && (
          <span className="font-mono text-xs font-semibold text-status-failed">
            <span aria-hidden="true">● </span>
            {errors} {errors === 1 ? "error" : "errors"}
          </span>
        )}
        <span className="text-xs text-muted-foreground">{status}</span>
        {seconds !== undefined && (
          <span className="font-mono text-xs text-muted-foreground">{formatDuration(seconds)}</span>
        )}
      </button>
    </div>
  );
}

/** The step's own failure, after its session's last row: its outcome, as an error notice shows. */
export function FailedEndRow({ outcome }: { outcome: string }) {
  return (
    <div className="py-1">
      <div className="flex items-baseline gap-2 rounded-md bg-status-failed/10 px-2 py-0.5 font-mono text-xs break-words text-status-failed">
        <span aria-hidden="true">✕</span>
        <span className="min-w-0">Step failed · {outcome}</span>
      </div>
    </div>
  );
}

/** A session's usage in one mono line: cost, tokens, turns and, for an answer, how long the step took. */
export function UsageLine({
  usage,
}: {
  usage: Pick<Answer, "costUsd" | "tokensIn" | "tokensOut" | "turns"> & {
    durationMs?: number | undefined;
  };
}) {
  const parts: ReactNode[] = [
    usage.costUsd === undefined ? "cost unknown" : formatUsd(usage.costUsd),
    <>
      <CompactNumber value={usage.tokensIn} /> tokens in · <CompactNumber value={usage.tokensOut} />{" "}
      out
    </>,
    usage.turns === undefined ? undefined : (
      <>
        <CompactNumber value={usage.turns} /> turns
      </>
    ),
    usage.durationMs === undefined ? undefined : formatDuration(usage.durationMs / 1000),
  ].filter(Boolean);
  return (
    <p className="font-mono text-xs text-muted-foreground">
      {parts.map((part, index) => (
        // the parts are fixed in number and order, so their index is their identity
        <Fragment key={index}>
          {index > 0 && " · "}
          {part}
        </Fragment>
      ))}
    </p>
  );
}

function AnswerFields({ answer }: { answer: Answer }) {
  if (!answer.structured)
    return answer.text ? (
      <CopyBox text={answer.text} label="Copy answer">
        <p className="reading break-words whitespace-pre-wrap">{answer.text}</p>
      </CopyBox>
    ) : null;
  return (
    <FieldList fields={Object.entries(answer.structured).filter(([key]) => key !== "status")} />
  );
}

export function AnswerCard({ answer }: { answer: Answer }) {
  const [view, setView] = useState<FieldsView>("fields");
  const status =
    typeof answer.structured?.status === "string" ? answer.structured.status : undefined;
  return (
    <section
      aria-label="Answer"
      className={cn(
        CARD,
        "my-2 flex flex-col gap-2 p-3 text-sm",
        answer.isError && "border-status-failed/50",
      )}
    >
      <div className="flex items-center gap-2">
        <Heading level="subsection" className="flex items-center gap-2">
          Answer
          <span className="rounded-md bg-paper-sunken px-1.5 font-mono text-xs font-normal">
            {status ?? answer.outcome}
          </span>
        </Heading>
        {answer.structured && (
          <FieldsSwitch label="Answer view" value={view} onChange={setView} className="ml-auto" />
        )}
      </div>
      {answer.structured && view === "json" ? (
        <JsonBlock value={answer.structured} label="Copy answer JSON" />
      ) : (
        <AnswerFields answer={answer} />
      )}
      <UsageLine usage={answer} />
    </section>
  );
}

export function ReturnedCard({ call, mark }: { call: ToolCall; mark?: Mark }) {
  if (!call.result) return null;
  return (
    <section
      aria-label="Returned"
      className={cn(
        CARD,
        "my-2 flex flex-col gap-2 p-3 text-sm",
        call.result.isError && "border-status-failed/50",
      )}
    >
      <Heading level="subsection" className={cn(call.result.isError && "text-status-failed")}>
        {call.result.isError ? "Failed" : "Returned"}
      </Heading>
      <CopyBox text={call.result.text} label="Copy what it returned">
        <p className="reading break-words whitespace-pre-wrap">
          {mark ? mark(call.result.text) : call.result.text}
        </p>
      </CopyBox>
    </section>
  );
}
