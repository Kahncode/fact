import { useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { RelativeTime } from "@/components/relative-time";
import { formatDuration } from "@/lib/format";
import { Tooltip } from "@/components/ui/tooltip";

type Run = Schemas["RunDetail"];

// The run's details under its header (which shows its outcome, duration, cost and outputs): who started it and how,
// the workflow and its build, when, its machine time and human wait, its tokens, and its id. Harness and model are
// per step, in the step's side panel.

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
      <Tooltip content={copied ? "Copied" : "Copy run id"}>
        <button
          type="button"
          onClick={copy}
          aria-label="Copy run id"
          className="rounded p-0.5 text-muted-foreground hover:bg-accent hover:text-foreground"
        >
          <CopyIcon />
        </button>
      </Tooltip>
      {copied && <span className="text-xs text-muted-foreground">Copied</span>}
    </span>
  );
}

function Tokens({ run }: { run: Run }) {
  const unknown = run.cost_unknown_steps;
  return (
    <>
      {tokens.format(run.tokens_in)} in · {tokens.format(run.tokens_out)} out
      <span className="block text-xs text-muted-foreground">
        {tokens.format(run.cache_read_tokens)} cache read
        {unknown > 0 && ` · ${String(unknown)} step(s) reported no cost`}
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

export function RunSummary({ run }: { run: Run }) {
  return (
    <dl
      aria-label="Run summary"
      className="grid grid-cols-[repeat(auto-fill,minmax(10rem,1fr))] gap-x-6 gap-y-3"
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
      <Item term="Total machine time">
        <span className="font-mono">{formatDuration(run.machine_seconds)}</span>
        <span className="block text-xs text-muted-foreground">
          human wait {formatDuration(run.human_wait_seconds)}
        </span>
      </Item>
      <Item term="Tokens">
        <Tokens run={run} />
      </Item>
      <Item term="Run id">
        <RunId id={run.id} />
      </Item>
    </dl>
  );
}
