import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";

import { CompactNumber } from "@/components/compact-number";
import { DataTable } from "@/components/data-table";
import { MergedLine } from "@/components/projects/merged-line";
import {
  mergedCount,
  projectState,
  type ProjectState,
  type ProjectSummary,
} from "@/components/projects/summary";
import { RelativeTime } from "@/components/relative-time";
import { StatusChip } from "@/components/ui/chip";
import type { Column } from "@/lib/table";
import { cn } from "@/lib/utils";
import type { Status } from "@/lib/status";

// The Projects page's table (docs/spec/11-ui-and-notifications.md, Projects and New project): one row per project with
// its state, what needs you, its runs going and next up, and its last 7 days. A row opens the project, an onboarding one
// its onboarding view.

const NUMBER = "font-mono tabular-nums";

const STATUSES: Record<ProjectState, Status> = {
  Active: "passed",
  Onboarding: "running",
  Paused: "waiting",
};

function StatePill({ state }: { state: ProjectState }) {
  return (
    <StatusChip status={STATUSES[state]} size="sm">
      {state}
    </StatusChip>
  );
}

/** A number of the activity, "…" while it loads. */
function activityCell(
  render: (activity: NonNullable<ProjectSummary["activity"]>) => ReactNode,
): Column<ProjectSummary>["cell"] {
  return ({ activity }) => <span className={NUMBER}>{activity ? render(activity) : "…"}</span>;
}

function Merged({ summary }: { summary: ProjectSummary }) {
  const { activity } = summary;
  if (!activity) return <span className={NUMBER}>…</span>;
  return (
    <span className="flex items-center gap-2 whitespace-nowrap">
      <MergedLine days={activity.merged_days} />
      <span className={cn(NUMBER, "font-semibold")}>{mergedCount(activity)}</span>
      {activity.last_merged_at && (
        <span className="text-xs text-ink-muted">
          · last <RelativeTime value={activity.last_merged_at} />
        </span>
      )}
    </span>
  );
}

const COLUMNS: Column<ProjectSummary>[] = [
  {
    id: "project",
    header: "Project",
    cell: ({ project }) => (
      <div className="flex flex-col">
        <Link
          data-row-link
          to={
            project.status === "onboarding" ? "/projects/$project/onboarding" : "/projects/$project"
          }
          params={{ project: project.name }}
          className="font-heading text-base font-semibold hover:underline"
        >
          {project.name}
        </Link>
        <code className="text-xs text-muted-foreground">{project.home_repo}</code>
      </div>
    ),
    sort: ({ project }) => project.name,
  },
  {
    id: "state",
    header: "State",
    cell: ({ project }) => <StatePill state={projectState(project)} />,
    sort: ({ project }) => projectState(project),
  },
  {
    id: "needs",
    header: "Needs you",
    cell: ({ needsYou }) => (
      <span className={cn(NUMBER, needsYou > 0 ? "font-bold" : "text-ink-muted")}>{needsYou}</span>
    ),
    sort: ({ needsYou }) => needsYou,
    align: "right",
  },
  {
    id: "load",
    header: "Running · next",
    cell: activityCell((a) => `${String(a.running)} · ${String(a.next_up)}`),
    sort: ({ activity }) => activity?.running ?? null,
    align: "right",
  },
  {
    id: "merged",
    header: "Merged, 7 days",
    cell: (summary) => <Merged summary={summary} />,
    sort: ({ activity }) => (activity ? mergedCount(activity) : null),
  },
  {
    id: "failed",
    header: "Failed runs",
    cell: activityCell((a) => <CompactNumber value={a.failed_runs} />),
    sort: ({ activity }) => activity?.failed_runs ?? null,
    align: "right",
  },
  {
    id: "cost",
    header: "Cost, 7 days",
    hint: "The known cost of the runs created in the last 7 days; +? when some steps reported none.",
    cell: activityCell((a) => (
      <CompactNumber value={a.cost_usd} usd suffix={a.cost_unknown_steps ? " +?" : ""} />
    )),
    sort: ({ activity }) => (activity ? Number(activity.cost_usd) : null),
    align: "right",
  },
];

export function ProjectsTable({ rows }: { rows: ProjectSummary[] }) {
  return (
    <DataTable
      label="Projects"
      columns={COLUMNS}
      rows={rows}
      rowKey={(row) => String(row.project.id)}
      linked
      rowKeys="Projects"
    />
  );
}
