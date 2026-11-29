import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { DataTable } from "@/components/data-table";
import { PullRequestLinks } from "@/components/links";
import { RelativeTime } from "@/components/relative-time";
import { StatusBadge } from "@/components/runs/run-bits";
import { apiDate, elapsedSeconds, formatDuration, formatUsd } from "@/lib/format";
import { OUTCOME_LABELS } from "@/lib/run-status";
import { runPullRequests } from "@/lib/pull-requests";
import type { Column } from "@/lib/table";

type Run = Schemas["RunOut"];

// Every run of a task, whatever its workflow, newest first (a task's page), each with the PRs it opened.

function ended(run: Run): string {
  if (!run.outcome) return "";
  return OUTCOME_LABELS[run.outcome] ?? run.outcome;
}

function columns(project: string, now: Date): Column<Run>[] {
  return [
    {
      id: "outcome",
      header: "Outcome",
      cell: (run) => (
        <Link
          data-row-link
          to="/$project/runs/$runId"
          params={{ project, runId: run.id }}
          className="inline-flex items-center gap-2 hover:underline"
        >
          <StatusBadge run={run} />
          {ended(run) && <span className="font-medium">{ended(run)}</span>}
        </Link>
      ),
      sort: (run) => ended(run) || run.status,
    },
    {
      id: "workflow",
      header: "Workflow",
      cell: (run) => run.workflow_type,
      sort: (run) => run.workflow_type,
    },
    {
      id: "when",
      header: "When",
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
      cell: (run) => formatUsd(run.cost_usd),
      sort: (run) => Number(run.cost_usd),
      align: "right",
      className: "font-mono whitespace-nowrap",
    },
    { id: "pr", header: "PR", cell: (run) => <PullRequestLinks prs={runPullRequests(run)} /> },
  ];
}

export function TaskRuns({
  project,
  runs,
  now,
}: {
  project: string;
  runs: readonly Run[];
  now: Date;
}) {
  if (runs.length === 0) {
    return <p className="text-sm text-muted-foreground">fact has not run this task yet.</p>;
  }
  return (
    <DataTable
      label="Runs of the task"
      columns={columns(project, now)}
      rows={runs}
      rowKey={(run) => run.id}
      linked
      minWidth="min-w-[40rem]"
    />
  );
}
