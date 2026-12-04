import { Fragment, type ReactNode, useState } from "react";

import { CompactNumber } from "@/components/compact-number";
import { LinkifiedText } from "@/components/linkified-text";
import {
  FieldList,
  FieldsSwitch,
  JsonBlock,
  type FieldsView,
} from "@/components/output/fields-view";
import { CopyBox } from "@/components/ui/copy-button";
import { Heading } from "@/components/ui/heading";
import { CARD } from "@/components/ui/surface";
import { formatDuration, formatUsd } from "@/lib/format";
import type { Agent, Answer, ToolCall } from "@/lib/transcript";
import { agentSeconds, agentStatus, callLabel, workSummary } from "@/lib/work-summary";
import { cn } from "@/lib/utils";
import type { Status } from "@/lib/status";
import { StatusDot } from "@/components/ui/status-dot";

// The rows of a transcript: an agent's message in full, a folded work row (a Disclosure line: mono 12 px, the card
// fill and a border once open), a subagent's one line, the answer card.

export function TextRow({ role, text }: { role: "agent" | "user"; text: string }) {
  return (
    <div
      className={cn(
        "reading py-2 text-sm leading-relaxed break-words whitespace-pre-wrap",
        role === "user" && "border-l-2 pl-3 text-muted-foreground",
      )}
    >
      <LinkifiedText text={text} />
    </div>
  );
}

/** `capped`: a result may be a whole file, so it scrolls past most of the window; an input shows whole. */
function Block({ label, text, capped }: { label: string; text: string; capped: boolean }) {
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
        <pre className="p-2 font-mono text-xs break-words whitespace-pre-wrap">{text}</pre>
      </CopyBox>
    </div>
  );
}

function CallRow({ call }: { call: ToolCall }) {
  const failed = call.result?.isError === true;
  return (
    <details className="group rounded-md border border-transparent px-2 py-1 open:border-border open:bg-card">
      <summary className="cursor-pointer truncate font-mono text-xs">
        <span className={cn(failed && "text-status-failed")}>{callLabel(call)}</span>
        {!call.result && <span className="text-muted-foreground"> · running</span>}
        {failed && <span className="text-status-failed"> · failed</span>}
      </summary>
      <div className="flex flex-col gap-2 py-2">
        <Block label="Input" text={JSON.stringify(call.input, null, 2)} capped={false} />
        <Block label={failed ? "Error" : "Result"} text={call.result?.text ?? ""} capped />
      </div>
    </details>
  );
}

/** Folded tool activity; open or not is kept by the list, as a row out of view is unmounted. */
export function WorkRow({
  calls,
  open,
  onToggle,
}: {
  calls: ToolCall[];
  open: boolean;
  onToggle: () => void;
}) {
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
        {workSummary(calls)}
      </button>
      {open && (
        <div role="group" aria-label="Tool calls" className="mb-1 ml-6 flex flex-col border-l pl-2">
          {calls.map((call) => (
            <CallRow key={call.id} call={call} />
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
}: {
  agent: Agent;
  open: boolean;
  onOpen: () => void;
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
        <span className="text-xs text-muted-foreground">{status}</span>
        {seconds !== undefined && (
          <span className="font-mono text-xs text-muted-foreground">{formatDuration(seconds)}</span>
        )}
      </button>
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

export function ReturnedCard({ call }: { call: ToolCall }) {
  if (!call.result) return null;
  return (
    <section aria-label="Returned" className={cn(CARD, "my-2 flex flex-col gap-2 p-3 text-sm")}>
      <Heading level="subsection">{call.result.isError ? "Failed" : "Returned"}</Heading>
      <CopyBox text={call.result.text} label="Copy what it returned">
        <p className="reading break-words whitespace-pre-wrap">{call.result.text}</p>
      </CopyBox>
    </section>
  );
}
