import type { Schemas } from "@/api/client";
import { PullRequestLinks, TaskLink } from "@/components/links";
import { RelativeTime } from "@/components/relative-time";
import {
  RunCost,
  RunDot,
  RunItemStatus,
  RunItemTitle,
  RunLink,
  RunPauseLine,
} from "@/components/runs/run-bits";
import { stageOrOutcome } from "@/lib/run-status";
import { apiDate, elapsedSeconds, formatDuration } from "@/lib/format";
import type { Column } from "@/lib/table";

type Run = Schemas["RunRow"];

// The columns of a table of runs (`DataTable`): the Runs page. The whole row opens the run's
// page; its status (the dot, then the stage it is at, or how it ended) is the row link, with what paused it under it;
// the task column is the task's own link, its PRs theirs.

export interface RunColumnsOptions {
  /** The project the runs are of: their link targets. */
  project: string;
  now: Date;
  /** On a narrow window each run is an item of a list: its task's title, then its status, task, time and cost. */
  list?: boolean;
}

/** Where a run's item shows each column; those left out are in the filters and on the run's page. */
function asItems(columns: Column<Run>[], { project, now }: RunColumnsOptions): Column<Run>[] {
  const items: Record<string, Pick<Column<Run>, "item" | "itemCell">> = {
    status: { item: 1, itemCell: (run) => <RunItemStatus run={run} /> },
    task: { item: "title", itemCell: (run) => <RunItemTitle run={run} project={project} /> },
    duration: {
      item: 3,
      itemCell: (run) => {
        const seconds = elapsedSeconds(run.started_at, run.ended_at, now);
        return seconds === null ? null : formatDuration(seconds);
      },
    },
    cost: { item: 4 },
  };
  const key: Column<Run> = {
    id: "key",
    header: "Key",
    cell: (run) => <TaskLink project={project} taskKey={run.task_key} url={run.task_url} short />,
    item: 2,
    itemOnly: true,
  };
  return [...columns.map((column) => ({ ...column, ...items[column.id] })), key];
}

export function runColumns(options: RunColumnsOptions): Column<Run>[] {
  const { project, now } = options;
  const columns: Column<Run>[] = [
    {
      id: "status",
      header: "Status",
      cell: (run) => (
        <div className="flex flex-col">
          <span className="inline-flex items-center gap-1.5 whitespace-nowrap">
            <RunDot run={run} />
            <RunLink run={run} project={project} />
          </span>
          <RunPauseLine run={run} />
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
  return options.list ? asItems(columns, options) : columns;
}
