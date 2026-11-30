import { useState } from "react";

import { LinkifiedText } from "@/components/linkified-text";
import { CopyBox } from "@/components/ui/copy-button";
import { Segmented } from "@/components/ui/segmented";
import { formatDuration, formatUsd } from "@/lib/format";
import type { Agent, Answer, ToolCall } from "@/lib/transcript";
import { agentSeconds, agentStatus, callLabel, workSummary } from "@/lib/work-summary";
import { cn } from "@/lib/utils";

// The rows of a transcript: an agent's message in full, a folded work row, a subagent's one line, the answer card.

const count = new Intl.NumberFormat("en-US");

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
      >
        <pre
          className={cn(
            "p-2 font-mono text-xs break-words whitespace-pre-wrap",
            capped && "max-h-[60vh] overflow-auto",
          )}
        >
          {text}
        </pre>
      </CopyBox>
    </div>
  );
}

function CallRow({ call }: { call: ToolCall }) {
  const failed = call.result?.isError === true;
  return (
    <details className="group rounded-md px-2 py-1 open:bg-card">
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
    <div className="py-1">
      <button
        type="button"
        aria-expanded={open}
        onClick={onToggle}
        className="flex w-full items-center gap-2 rounded-md px-2 py-1 text-left text-sm text-muted-foreground hover:bg-accent"
      >
        <span aria-hidden="true">{open ? "▾" : "▸"}</span>
        {workSummary(calls)}
      </button>
      {open && (
        <div role="group" aria-label="Tool calls" className="ml-5 flex flex-col border-l pl-2">
          {calls.map((call) => (
            <CallRow key={call.id} call={call} />
          ))}
        </div>
      )}
    </div>
  );
}

const STATUS_TONE = {
  running: "bg-status-running animate-pulse",
  failed: "bg-status-failed",
  done: "bg-status-passed",
} as const;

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
          "flex w-full items-center gap-2 rounded-md border px-2 py-1.5 text-left text-sm hover:bg-accent",
          open && "border-sage bg-paper-sunken",
        )}
      >
        <span
          aria-hidden="true"
          className={cn("size-2 shrink-0 rounded-full", STATUS_TONE[status])}
        />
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

function Value({ value }: { value: unknown }) {
  if (typeof value === "string")
    return <p className="reading break-words whitespace-pre-wrap">{value}</p>;
  if (Array.isArray(value) && value.every((item) => typeof item === "string")) {
    if (value.length === 0) return <p className="text-muted-foreground">None</p>;
    return (
      <ul className="list-disc pl-5">
        {value.map((item, i) => (
          <li key={i}>{item}</li>
        ))}
      </ul>
    );
  }
  return <JsonBlock value={value} />;
}

export function JsonBlock({ value, label = "Copy JSON" }: { value: unknown; label?: string }) {
  const json = JSON.stringify(value, null, 2);
  return (
    <CopyBox text={json} label={label} className="rounded-md bg-paper-sunken">
      <pre className="max-h-[60vh] overflow-auto p-2 font-mono text-xs break-words whitespace-pre-wrap">
        {json}
      </pre>
    </CopyBox>
  );
}

function Usage({ answer }: { answer: Answer }) {
  const parts = [
    answer.costUsd === undefined ? "cost unknown" : formatUsd(answer.costUsd),
    `${count.format(answer.tokensIn)} tokens in · ${count.format(answer.tokensOut)} out`,
    answer.turns === undefined ? undefined : `${count.format(answer.turns)} turns`,
    answer.durationMs === undefined ? undefined : formatDuration(answer.durationMs / 1000),
  ].filter(Boolean);
  return <p className="font-mono text-xs text-muted-foreground">{parts.join(" · ")}</p>;
}

type AnswerView = "fields" | "json";

const ANSWER_VIEWS = [
  { id: "fields", label: "Fields" },
  { id: "json", label: "JSON" },
] as const;

function AnswerFields({ answer }: { answer: Answer }) {
  if (!answer.structured)
    return answer.text ? (
      <CopyBox text={answer.text} label="Copy answer">
        <p className="reading break-words whitespace-pre-wrap">{answer.text}</p>
      </CopyBox>
    ) : null;
  const fields = Object.entries(answer.structured).filter(([key]) => key !== "status");
  return (
    <dl className="flex flex-col gap-2">
      {fields.map(([key, value]) => (
        <div key={key}>
          <dt className="text-xs text-muted-foreground">{key}</dt>
          <dd>
            <Value value={value} />
          </dd>
        </div>
      ))}
    </dl>
  );
}

export function AnswerCard({ answer }: { answer: Answer }) {
  const [view, setView] = useState<AnswerView>("fields");
  const status =
    typeof answer.structured?.status === "string" ? answer.structured.status : undefined;
  return (
    <section
      aria-label="Answer"
      className={cn(
        "my-2 flex flex-col gap-2 rounded-md border bg-card p-3 text-sm",
        answer.isError && "border-status-failed/50",
      )}
    >
      <div className="flex items-center gap-2">
        <h3 className="flex items-center gap-2 font-semibold">
          Answer
          <span className="rounded-md bg-paper-sunken px-1.5 font-mono text-xs font-normal">
            {status ?? (answer.isError ? `error: ${answer.subtype}` : answer.subtype)}
          </span>
        </h3>
        {answer.structured && (
          <Segmented
            label="Answer view"
            segments={ANSWER_VIEWS}
            value={view}
            onChange={setView}
            className="ml-auto"
          />
        )}
      </div>
      {answer.structured && view === "json" ? (
        <JsonBlock value={answer.structured} label="Copy answer JSON" />
      ) : (
        <AnswerFields answer={answer} />
      )}
      <Usage answer={answer} />
    </section>
  );
}

export function ReturnedCard({ call }: { call: ToolCall }) {
  if (!call.result) return null;
  return (
    <section aria-label="Returned" className="my-2 rounded-md border bg-card p-3 text-sm">
      <h3 className="font-semibold">{call.result.isError ? "Failed" : "Returned"}</h3>
      <CopyBox text={call.result.text} label="Copy what it returned">
        <p className="reading break-words whitespace-pre-wrap">{call.result.text}</p>
      </CopyBox>
    </section>
  );
}
