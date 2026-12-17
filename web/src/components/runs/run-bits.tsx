import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { formatUsd } from "@/lib/format";
import { runState, runStatus, stageOrOutcome } from "@/lib/run-status";
import { holdText } from "@/lib/run-wait";
import { Tooltip } from "@/components/ui/tooltip";
import { StatusDot } from "@/components/ui/status-dot";

type Run = Schemas["RunRow"];

// Pieces the Runs page, the run page and a task's page share: the status badge (where the run stands, or how it
// ended), a row's cost, its link, and what holds it (its pool's pause).

export function StatusBadge({ run }: { run: { status: string; outcome: string | null } }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-sm">
      <StatusDot status={runStatus(run)} />
      {runState(run)}
    </span>
  );
}

/** The run's status dot alone, its state (queued, running, waiting, or how it ended) in its tooltip. */
export function RunDot({ run }: { run: { status: string; outcome: string | null } }) {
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

/** "Held" beside a run its pool's pause holds, until when and why in its tooltip; nothing for any other run. */
export function RunHeld({ run }: { run: Run }) {
  const hold = run.pool_hold;
  if (!hold) return null;
  return (
    <Tooltip content={hold.detail}>
      <span className="text-sm text-ink-muted">{holdText(hold)}</span>
    </Tooltip>
  );
}
