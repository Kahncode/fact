import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { useTask } from "@/api/task-queries";
import { LiveQuery } from "@/components/states";
import { Description } from "@/components/tasks/task-detail";
import { TaskSidebar } from "@/components/tasks/task-sidebar";
import { FoldedCard } from "@/components/ui/folded-card";
import { StatusDot } from "@/components/ui/status-dot";
import { elapsedSeconds, formatDuration, formatUsd } from "@/lib/format";
import { runState, runStatus } from "@/lib/run-status";
import { useNow } from "@/lib/use-now";

type Run = Schemas["RunOut"];

/** The task's runs as a list, newest first: which one, where it stands, its time and cost. */
function RunRows({ project, runs }: { project: string; runs: readonly Run[] }) {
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

/**
 * The task an inbox item is about, on a narrow window (docs/spec/ui-inbox.md, On a narrow window): its description
 * whole, then its runs and what fact controls of it, each a folded card. Its title and key are the item's own.
 */
export function TaskFolds({ project, taskKey }: { project: string; taskKey: string }) {
  const task = useTask(project, taskKey);
  return (
    <section aria-label="Task" className="flex min-w-0 flex-col gap-3">
      <LiveQuery
        query={task}
        source="the task tracker"
        loading="Loading the task…"
        failed={`Could not load ${taskKey}.`}
      >
        {(detail, { placeholder, note }) => (
          <>
            {note}
            <Description task={detail} placeholder={placeholder} />
            <FoldedCard title="Runs" value={placeholder ? "–" : detail.runs.length}>
              <RunRows project={project} runs={detail.runs} />
            </FoldedCard>
            <FoldedCard
              title="Details"
              value={[detail.effective_priority ?? detail.priority, detail.type]
                .filter(Boolean)
                .join(", ")}
            >
              <TaskSidebar project={project} task={detail} />
            </FoldedCard>
          </>
        )}
      </LiveQuery>
    </section>
  );
}
