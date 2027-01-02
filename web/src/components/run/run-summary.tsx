import { createContext, use, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { Icon } from "@/components/icons";
import { RelativeTime } from "@/components/relative-time";
import { formatDuration } from "@/lib/format";
import { CopyButton } from "@/components/ui/copy-button";
import { cn } from "@/lib/utils";

type Run = Schemas["RunDetail"];

// The run's details (its header shows its outcome, duration, cost and outputs; its usage table its tokens): who
// started it and how, the workflow and its build, when, its machine time and its time waiting for a person, and its id. Harness and model
// are per step; under its id, the link to its workflow in Temporal (a factory admin's only: the API gives no one else one). In the page's flow, under its main column, as a grid; `beside`, from 1860 px (room for them right of
// the 1280 px page, which keeps its width), in the window's right margin as a sidebar like the task page's: sections
// separated by thin rules. The run page passes `beside` only while no step is open, as the step's panel takes that room.

const Beside = createContext(false);

function Item({ term, children }: { term: string; children: ReactNode }) {
  const beside = use(Beside);
  return (
    <div
      className={cn(
        "flex min-w-0 flex-col gap-0.5",
        beside &&
          "min-[1860px]:border-b min-[1860px]:py-3 min-[1860px]:first:pt-0 min-[1860px]:last:border-b-0",
      )}
    >
      <dt className={cn("text-xs text-muted-foreground", beside && "min-[1860px]:font-semibold")}>
        {term}
      </dt>
      <dd className="text-sm">{children}</dd>
    </div>
  );
}

/** The run's id, to copy, over the link to its workflow in Temporal when the API gave one (factory admins). */
function RunId({ id, temporalUrl }: { id: string; temporalUrl: string | null | undefined }) {
  return (
    <>
      <span className="inline-flex max-w-full items-center gap-1">
        <code className="min-w-0 text-xs wrap-anywhere">{id}</code>
        <CopyButton text={id} label="Copy run id" className="p-0.5" />
      </span>
      {temporalUrl && (
        <a
          href={temporalUrl}
          target="_blank"
          rel="noreferrer"
          className="flex items-center gap-1 text-xs text-muted-foreground hover:text-sage-ink hover:underline"
        >
          Open in Temporal
          <Icon name="external" className="size-3" />
        </a>
      )}
    </>
  );
}

function Build({ run }: { run: Run }) {
  return (
    <>
      {run.workflow_type}
      <span className="block font-mono text-xs wrap-anywhere text-muted-foreground">
        {run.worker_version ?? "no build yet"}
        {run.fact_version && ` · fact ${run.fact_version}`}
      </span>
    </>
  );
}

export function RunSummary({ run, beside = false }: { run: Run; beside?: boolean }) {
  return (
    <Beside value={beside}>
      <dl
        aria-label="Run summary"
        className={cn(
          "grid grid-cols-[repeat(auto-fill,minmax(10rem,1fr))] gap-x-6 gap-y-3",
          beside &&
            "min-[1860px]:absolute min-[1860px]:top-0 min-[1860px]:left-full min-[1860px]:ml-8 min-[1860px]:flex min-[1860px]:w-64 min-[1860px]:flex-col min-[1860px]:gap-0",
        )}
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
            waiting for you {formatDuration(run.human_wait_seconds)}
          </span>
        </Item>
        <Item term="Run id">
          <RunId id={run.id} temporalUrl={run.temporal_url} />
        </Item>
      </dl>
    </Beside>
  );
}
