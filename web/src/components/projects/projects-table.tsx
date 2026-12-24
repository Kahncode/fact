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
import { StatusDot } from "@/components/ui/status-dot";
import type { Column } from "@/lib/table";
import { cn } from "@/lib/utils";
import type { Status } from "@/lib/status";

// The Projects page's table (docs/spec/ui-home.md, Projects and New project): one row per project with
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

/** The project's name, the link its row follows: to its Home, or to its setup until it is live. */
function ProjectLink({
  project,
  className,
}: {
  project: ProjectSummary["project"];
  className: string;
}) {
  return (
    <Link
      data-row-link
      to={project.status === "onboarding" ? "/projects/$project/onboarding" : "/projects/$project"}
      params={{ project: project.name }}
      className={cn("font-heading font-semibold hover:underline", className)}
    >
      {project.name}
    </Link>
  );
}

/** Its state on an item's line, as a dot and its word. */
function StateItem({ state }: { state: ProjectState }) {
  return (
    <span className="inline-flex items-center gap-1.5">
      <StatusDot status={STATUSES[state]} />
      {state}
    </span>
  );
}

/** What needs you and what runs, on the item's line; an onboarding project has only its repository to show. */
function needsItem({ project, needsYou }: ProjectSummary) {
  if (project.status === "onboarding") return <code>{project.home_repo}</code>;
  return (
    <span className={needsYou > 0 ? "font-semibold text-ink" : undefined}>{needsYou} need you</span>
  );
}

/** A number of an active project's 7 days on the item's line; nothing before it is read. */
function activityItem(
  render: (activity: NonNullable<ProjectSummary["activity"]>) => ReactNode,
): Column<ProjectSummary>["cell"] {
  return ({ project, activity }) =>
    activity && project.status !== "onboarding" ? render(activity) : null;
}

const COLUMNS: Column<ProjectSummary>[] = [
  {
    id: "project",
    header: "Project",
    cell: ({ project }) => (
      <div className="flex flex-col">
        <ProjectLink project={project} className="text-base" />
        <code className="text-xs text-muted-foreground">{project.home_repo}</code>
      </div>
    ),
    sort: ({ project }) => project.name,
    item: "title",
    itemCell: ({ project }) => (
      <ProjectLink project={project} className="focus-visible:outline-none" />
    ),
  },
  {
    id: "state",
    header: "State",
    cell: ({ project }) => <StatePill state={projectState(project)} />,
    sort: ({ project }) => projectState(project),
    item: 1,
    itemCell: ({ project }) => <StateItem state={projectState(project)} />,
  },
  {
    id: "needs",
    header: "Needs you",
    cell: ({ needsYou }) => (
      <span className={cn(NUMBER, needsYou > 0 ? "font-bold" : "text-ink-muted")}>{needsYou}</span>
    ),
    sort: ({ needsYou }) => needsYou,
    item: 2,
    itemCell: needsItem,
    align: "right",
  },
  {
    id: "load",
    header: "Running · next",
    cell: activityCell((a) => `${String(a.running)} · ${String(a.next_up)}`),
    sort: ({ activity }) => activity?.running ?? null,
    item: 3,
    itemCell: activityItem((a) => `${String(a.running)} running, ${String(a.next_up)} next`),
    align: "right",
  },
  {
    id: "merged",
    header: "Merged, 7 days",
    cell: (summary) => <Merged summary={summary} />,
    sort: ({ activity }) => (activity ? mergedCount(activity) : null),
    item: 4,
    itemCell: activityItem((a) => `${String(mergedCount(a))} merged`),
  },
  {
    id: "failed",
    header: "Failed runs",
    cell: activityCell((a) => <CompactNumber value={a.failed_runs} />),
    sort: ({ activity }) => activity?.failed_runs ?? null,
    item: 5,
    itemCell: activityItem((a) => (a.failed_runs > 0 ? `${String(a.failed_runs)} failed` : null)),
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
    item: 6,
    itemCell: activityItem((a) => (
      <CompactNumber value={a.cost_usd} usd suffix={a.cost_unknown_steps ? "+?" : ""} />
    )),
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
