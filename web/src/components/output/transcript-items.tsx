import { Fragment, type ReactNode, useState } from "react";

import { CompactNumber } from "@/components/compact-number";
import { LinkifiedText } from "@/components/linkified-text";
import {
  FieldList,
  FieldsSwitch,
  JsonBlock,
  type FieldsView,
} from "@/components/output/fields-view";
import {
  HIGHLIGHT,
  useScrollIntoView,
  type Highlight,
  type Mark,
} from "@/components/output/transcript-highlight";
import { CopyBox } from "@/components/ui/copy-button";
import { Heading } from "@/components/ui/heading";
import { CARD } from "@/components/ui/surface";
import { formatDuration, formatUsd } from "@/lib/format";
import type { Agent, Answer, ToolCall } from "@/lib/transcript";
import { agentSeconds, agentStatus } from "@/lib/work-summary";
import { cn } from "@/lib/utils";
import type { Status } from "@/lib/status";
import { StatusDot } from "@/components/ui/status-dot";

// The rows of a transcript: an agent's message in full, a folded work row (a Disclosure line: mono 12 px, the card
// fill and a border once open), a subagent's one line, the answer card. Each row of a pane sits beside its number in
// a gutter (`NumberedRow`). Errors are never hidden: a failed call is red on the failed tint, a folded line counts its
// failed calls, a subagent line the errors its transcript holds. A row or call the error stepper or a search moved
// to is highlighted and brought to the middle of the pane (`Highlight`, in `transcript-highlight.ts`). An edit call
// (any harness's edit tool, `readEdit`) opens on its diff, whole, with `+N −M` after its label, its input one click
// away; a Codex patch, which carries no text, lists its files and how each changed. The work row and its calls are
// `transcript-calls.tsx`.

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

const AGENT_STATUS = {
  running: "running",
  failed: "failed",
  done: "passed",
  stopped: "queued",
  unfinished: "queued",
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
      {answer.error && <p className="reading break-words whitespace-pre-wrap">{answer.error}</p>}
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
