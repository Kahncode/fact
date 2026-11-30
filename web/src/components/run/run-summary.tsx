import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { RelativeTime } from "@/components/relative-time";
import { formatDuration } from "@/lib/format";
import { CopyButton } from "@/components/ui/copy-button";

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

function RunId({ id }: { id: string }) {
  return (
    <span className="inline-flex items-center gap-1">
      <code className="text-xs">{id}</code>
      <CopyButton text={id} label="Copy run id" className="p-0.5" />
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
