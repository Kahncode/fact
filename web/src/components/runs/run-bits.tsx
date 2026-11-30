import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { formatUsd } from "@/lib/format";
import { runState, runTone, stageOrOutcome } from "@/lib/run-status";
import { cn } from "@/lib/utils";
import { Tooltip } from "@/components/ui/tooltip";

type Run = Schemas["RunRow"];

// Pieces the Runs page, the run page and a task's page share: the status badge (where the run stands, or how it
// ended), a row's cost and its link.

export function StatusBadge({ run }: { run: { status: string; outcome: string | null } }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-sm">
      <span aria-hidden="true" className={cn("size-2.5 shrink-0 rounded-full", runTone(run))} />
      {runState(run)}
    </span>
  );
}

/** The run's status dot alone, its state (queued, running, waiting, or how it ended) in its tooltip. */
export function RunDot({ run }: { run: { status: string; outcome: string | null } }) {
  return (
    <Tooltip content={runState(run)}>
      <span
        role="img"
        aria-label={runState(run)}
        className={cn("size-2.5 shrink-0 rounded-full", runTone(run))}
      />
    </Tooltip>
  );
}

export function RunCost({ run }: { run: Run }) {
  const unknown = run.cost_unknown_steps;
  return (
    <Tooltip
      content={unknown > 0 ? `${String(unknown)} agent step(s) reported no cost` : undefined}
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
