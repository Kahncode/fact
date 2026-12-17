import type { Schemas } from "@/api/client";
import { PullRequestLinks, TaskLink } from "@/components/links";
import { RelativeTime } from "@/components/relative-time";
import { RunCost, RunDot, RunHeld, RunLink } from "@/components/runs/run-bits";
import { stageOrOutcome } from "@/lib/run-status";
import { apiDate, elapsedSeconds, formatDuration } from "@/lib/format";
import type { Column } from "@/lib/table";

type Run = Schemas["RunRow"];

// The columns of a table of runs (`DataTable`): the Runs page. The whole row opens the run's
// page; its status (the dot, then the stage it is at, or how it ended) is the row link, with what holds it under it;
// the task column is the task's own link, its PRs theirs.

export interface RunColumnsOptions {
  /** The project the runs are of: their link targets. */
  project: string;
  now: Date;
}

export function runColumns({ project, now }: RunColumnsOptions): Column<Run>[] {
  return [
    {
      id: "status",
      header: "Status",
      cell: (run) => (
        <div className="flex flex-col">
          <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
            <RunDot run={run} />
            <RunLink run={run} project={project} />
          </span>
          <RunHeld run={run} />
        </div>
      ),
      sort: (run) => `${run.status}:${stageOrOutcome(run)}`,
    },
    {
      id: "task",
      header: "Task",
      cell: (run) => (
        <div className="flex max-w-80 min-w-0 flex-col">
          <TaskLink project={project} taskKey={run.task_key} url={run.task_url} />
          {run.task_title && <p className="truncate">{run.task_title}</p>}
        </div>
      ),
      sort: (run) => run.task_key,
    },
    {
      id: "workflow",
      header: "Workflow",
      cell: (run) => run.workflow_type,
      sort: (run) => run.workflow_type,
      className: "whitespace-nowrap",
    },
    {
      id: "started",
      header: "Started",
      cell: (run) => <RelativeTime value={run.started_at ?? run.created_at} />,
      sort: (run) => apiDate(run.started_at ?? run.created_at).getTime(),
      className: "whitespace-nowrap",
    },
    {
      id: "duration",
      header: "Duration",
      cell: (run) => {
        const seconds = elapsedSeconds(run.started_at, run.ended_at, now);
        return seconds === null ? "—" : formatDuration(seconds);
      },
      sort: (run) => elapsedSeconds(run.started_at, run.ended_at, now),
      align: "right",
      className: "font-mono whitespace-nowrap",
    },
    {
      id: "cost",
      header: "Cost",
      cell: (run) => <RunCost run={run} />,
      sort: (run) => Number(run.cost_usd),
      align: "right",
      className: "whitespace-nowrap",
    },
    { id: "prs", header: "PRs", cell: (run) => <PullRequestLinks prs={run.prs} /> },
  ];
}
