import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { formatUsd } from "@/lib/format";
import { runState, runStatus, stageOrOutcome, type RunStanding } from "@/lib/run-status";
import { pauseText } from "@/lib/run-wait";
import { Tooltip } from "@/components/ui/tooltip";
import { StatusDot } from "@/components/ui/status-dot";

type Run = Schemas["RunRow"];

// Pieces the Runs page, the run page and a task's page share: the status badge (where the run stands, or how it
// ended), a row's cost, its link, and what paused it.

export function StatusBadge({ run }: { run: RunStanding }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-sm">
      <StatusDot status={runStatus(run)} />
      {runState(run)}
    </span>
  );
}

/** The run's status dot alone, its state (queued, running, waiting, paused, or how it ended) in its tooltip. */
export function RunDot({ run }: { run: RunStanding }) {
  return (
    <Tooltip content={runState(run)}>
      <span role="img" aria-label={runState(run)} className="inline-flex shrink-0">
        <StatusDot status={runStatus(run)} />
      </span>
    </Tooltip>
  );
}

export function RunCost({ run }: { run: Run }) {
  const unknown = run.cost_unknown_steps;
  return (
    <Tooltip
      content={
        unknown > 0
          ? `${String(unknown)} ${unknown === 1 ? "step" : "steps"} reported no cost`
          : undefined
      }
    >
      <span className="font-mono">
        {formatUsd(run.cost_usd)}
        {unknown > 0 && <span className="text-muted-foreground">+?</span>}
      </span>
    </Tooltip>
  );
}

export function RunLink({ run, project }: { run: Run; project: string | undefined }) {
  const text = stageOrOutcome(run);
  if (!project) return <span>{text}</span>;
  return (
    <Link
      data-row-link
      to="/projects/$project/runs/$runId"
      params={{ project, runId: run.id }}
      className="hover:underline"
    >
      {text}
    </Link>
  );
}

/** The run's task, by its title: the link its item follows on a narrow window, to the run. */
export function RunItemTitle({ run, project }: { run: Run; project: string }) {
  return (
    <Link
      data-row-link
      to="/projects/$project/runs/$runId"
      params={{ project, runId: run.id }}
      className="hover:underline focus-visible:outline-none"
    >
      {run.task_title ?? run.task_key}
    </Link>
  );
}

/** Where the run stands on its item's line: "Running · Implement", what paused it, or how it ended. */
export function RunItemStatus({ run }: { run: Run }) {
  if (run.paused) {
    return (
      <span>
        <StatusDot status="paused" className="-mt-0.5" /> Paused · {pauseText(run.paused)}
      </span>
    );
  }
  const stage = run.status === "finished" ? undefined : run.current_stage?.label;
  return (
    <span className="inline-flex flex-wrap items-center gap-x-1.5">
      <StatusBadge run={run} />
      {stage && <span>· {stage}</span>}
    </span>
  );
}

/** What paused a run and until when, under its status; nothing for any other run. */
export function RunPauseLine({ run }: { run: Run }) {
  if (!run.paused) return null;
  return <span className="text-muted-foreground">{pauseText(run.paused)}</span>;
}
