import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { StatusDot } from "@/components/ui/status-dot";
import { elapsedSeconds, formatDuration, formatUsd } from "@/lib/format";
import { runState, runStatus } from "@/lib/run-status";
import { useNow } from "@/lib/use-now";

type Run = Schemas["RunOut"];

/**
 * A task's runs as a list in a folded card (`FoldedCard`), newest first: which one, where it stands, its time and cost.
 * `runs` ends with the task's first run, which the numbers count from.
 */
export function RunRows({ project, runs }: { project: string; runs: readonly Run[] }) {
  const now = useNow();
  if (runs.length === 0) {
    return <p className="text-sm text-muted-foreground">fact has not run this task yet.</p>;
  }
  return (
    <ul aria-label="Runs of the task" className="-mx-4 -my-3 divide-y">
      {runs.map((run, index) => {
        const seconds = elapsedSeconds(run.started_at, run.ended_at, now);
        return (
          <li key={run.id}>
            <Link
              to="/projects/$project/runs/$runId"
              params={{ project, runId: run.id }}
              className="flex min-h-11 items-center gap-2 px-4 py-2 text-sm hover:bg-accent"
            >
              <StatusDot status={runStatus(run)} />
              <span className="min-w-0 flex-1">
                Run {runs.length - index}, {runState(run).toLowerCase()}
              </span>
              <span className="font-mono text-xs text-muted-foreground">
                {seconds !== null && `${formatDuration(seconds)}, `}
                {formatUsd(run.cost_usd)}
              </span>
            </Link>
          </li>
        );
      })}
    </ul>
  );
}
