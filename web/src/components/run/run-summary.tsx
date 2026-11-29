import { useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { RelativeTime } from "@/components/relative-time";
import { formatDuration, formatUsd } from "@/lib/format";

type Run = Schemas["RunDetail"];

// The run's summary in its header: who started it and how, the workflow and its build, when, how long (machine
// time and human wait), what it cost, and its id. Harness and model are per step, in the step's side panel.

const tokens = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });

function Item({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-xs text-muted-foreground">{term}</dt>
      <dd className="text-sm">{children}</dd>
    </div>
  );
}

function CopyIcon() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 16 16"
      className="size-3.5"
      fill="none"
      stroke="currentColor"
    >
      <rect x="5.5" y="5.5" width="8" height="8" rx="1.5" />
      <path d="M10.5 3.5v-1a1 1 0 0 0-1-1h-6a1 1 0 0 0-1 1v6a1 1 0 0 0 1 1h1" />
    </svg>
  );
}

function RunId({ id }: { id: string }) {
  const [copied, setCopied] = useState(false);
  const copy = () => {
    void navigator.clipboard.writeText(id).then(() => {
      setCopied(true);
    });
  };
  return (
    <span className="inline-flex items-center gap-1.5">
      <code className="text-xs">{id}</code>
      <button
        type="button"
        onClick={copy}
        aria-label="Copy run id"
        title={copied ? "Copied" : "Copy run id"}
        className="rounded p-0.5 text-muted-foreground hover:bg-accent hover:text-foreground"
      >
        <CopyIcon />
      </button>
      {copied && <span className="text-xs text-muted-foreground">Copied</span>}
    </span>
  );
}

function elapsed(run: Run, now: Date): number | null {
  if (!run.started_at) return null;
  const end = run.ended_at ? new Date(run.ended_at) : now;
  return (end.getTime() - new Date(run.started_at).getTime()) / 1000;
}

function Cost({ run }: { run: Run }) {
  const unknown = run.cost_unknown_steps;
  return (
    <>
      <span className="font-mono font-semibold">{formatUsd(run.cost_usd)}</span>
      {unknown > 0 && (
        <span className="text-muted-foreground">
          {" "}
          + {String(unknown)} step(s) with no reported cost
        </span>
      )}
      <span className="block text-xs text-muted-foreground">
        {tokens.format(run.tokens_in)} tokens in · {tokens.format(run.tokens_out)} out ·{" "}
        {tokens.format(run.cache_read_tokens)} cache read
      </span>
    </>
  );
}

function Build({ run }: { run: Run }) {
  return (
    <>
      {run.workflow_type}
      <span className="block font-mono text-xs text-muted-foreground">
        {run.worker_version ?? "no build yet"}
        {run.fact_version && ` · fact ${run.fact_version}`}
      </span>
    </>
  );
}

export function RunSummary({ run, now }: { run: Run; now: Date }) {
  const total = elapsed(run, now);
  return (
    <dl
      aria-label="Run summary"
      className="grid grid-cols-2 gap-x-6 gap-y-3 sm:grid-cols-3 lg:grid-cols-6"
    >
      <Item term="Started by">
        {run.started_by} · {run.trigger}
      </Item>
      <Item term="Workflow and build">
        <Build run={run} />
      </Item>
      <Item term="Started">
        {run.started_at ? <RelativeTime value={run.started_at} /> : "Not yet"}
      </Item>
      <Item term="Ended">{run.ended_at ? <RelativeTime value={run.ended_at} /> : "—"}</Item>
      <Item term="Total time">
        <span className="font-mono font-semibold">
          {total === null ? "—" : formatDuration(total)}
        </span>
        <span className="block text-xs text-muted-foreground">
          machine {formatDuration(run.machine_seconds)} · human wait{" "}
          {formatDuration(run.human_wait_seconds)}
        </span>
      </Item>
      <Item term="Cost">
        <Cost run={run} />
      </Item>
      <Item term="Run id">
        <RunId id={run.id} />
      </Item>
    </dl>
  );
}
