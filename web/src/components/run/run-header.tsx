import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { Icon } from "@/components/icons";
import { PullRequestLink, TaskLink } from "@/components/links";
import { elapsedSeconds, formatDuration, formatUsd } from "@/lib/format";
import { runState, runTone } from "@/lib/run-status";
import { waitReason } from "@/lib/run-wait";
import { cn } from "@/lib/utils";

type Run = Schemas["RunDetail"];
type Live = Schemas["WorkflowStatus"];

// The top of the run page, outcome and outputs first: the task (`TaskLink`), how the run ended or where it is and why
// it waits, its duration and cost, and what it produced (a change set's PRs, a deployment's URL); beside the task, a
// small link to the run's workflow in Temporal.

function Deployments({ outputs }: { outputs: Run["outputs"] }) {
  const deployed = (outputs ?? []).filter((output) => output.kind === "deployment" && output.url);
  if (deployed.length === 0) return null;
  return (
    <ul aria-label="Deployments" className="flex flex-wrap gap-2 text-sm">
      {deployed.map((output) => (
        <li key={output.key}>
          <a
            href={output.url ?? undefined}
            target="_blank"
            rel="noreferrer"
            className="inline-flex items-center gap-1 text-sage-ink hover:underline"
          >
            {output.key}
            <Icon name="external" className="size-3.5" />
          </a>
        </li>
      ))}
    </ul>
  );
}

function Figure({
  label,
  icon,
  children,
}: {
  label: string;
  icon: "time" | "cost";
  children: ReactNode;
}) {
  return (
    <div role="group" aria-label={label} className="flex items-center gap-1.5">
      <Icon name={icon} className="text-ink-muted" />
      <span className="font-mono text-lg font-bold">{children}</span>
    </div>
  );
}

function Outcome({ run, live }: { run: Run; live: Live | undefined }) {
  const reason = waitReason(run, live);
  return (
    <div className="flex flex-wrap items-center gap-2">
      <span className="inline-flex items-center gap-2 rounded-md border bg-card px-2.5 py-1 font-medium">
        <span aria-hidden="true" className={cn("size-3 shrink-0 rounded-full", runTone(run))} />
        {runState(run)}
      </span>
      {reason && (
        <span role="status" className="rounded-md bg-status-waiting/20 px-2 py-1 text-sm">
          {reason}
        </span>
      )}
    </div>
  );
}

export function RunHeader({
  run,
  live,
  project,
  now,
}: {
  run: Run;
  live: Live | undefined;
  project: string | undefined;
  now: Date;
}) {
  const total = elapsedSeconds(run.started_at, run.ended_at, now);
  const prs = run.prs ?? [];
  const repos = new Set(prs.map((pr) => pr.repo));
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-col gap-1">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <TaskLink project={project} taskKey={run.task_key} url={run.task_url} />
          {run.temporal_url && (
            <a
              href={run.temporal_url}
              target="_blank"
              rel="noreferrer"
              className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-sage-ink hover:underline"
            >
              Open in Temporal
              <Icon name="external" className="size-3" />
            </a>
          )}
        </div>
        <h1 className="text-3xl font-semibold wrap-anywhere">
          {run.task_title ?? `Run ${run.workflow_id}`}
        </h1>
      </div>
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
        <Outcome run={run} live={live} />
        <Figure label="Duration" icon="time">
          {total === null ? "—" : formatDuration(total)}
        </Figure>
        <Figure label="Total cost" icon="cost">
          {formatUsd(run.cost_usd)}
          {run.cost_unknown_steps > 0 && <span className="text-muted-foreground">+?</span>}
        </Figure>
        {prs.length > 0 && (
          <ul aria-label="Pull requests" className="flex flex-wrap items-center gap-3">
            {prs.map((pr) => (
              <li key={pr.url} className="rounded-md border bg-card px-2 py-1">
                <PullRequestLink pr={pr} withRepo={repos.size > 1} />
              </li>
            ))}
          </ul>
        )}
        <Deployments outputs={run.outputs} />
      </div>
    </div>
  );
}
