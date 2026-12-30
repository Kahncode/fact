import { Link } from "@tanstack/react-router";
import { useRef, type ReactNode } from "react";

import { CompactNumber } from "@/components/compact-number";
import { DataTable } from "@/components/data-table";
import { MergedLine } from "@/components/projects/merged-line";
import { ProjectRows } from "@/components/projects/project-summary";
import {
  mergedCount,
  PROJECT_STATE_STATUS,
  projectLink,
  projectState,
  type ProjectState,
  type ProjectSummary,
} from "@/components/projects/summary";
import { RelativeTime } from "@/components/relative-time";
import { StatusChip } from "@/components/ui/chip";
import { useNarrow } from "@/lib/narrow";
import { useRowKeys } from "@/lib/row-keys";
import type { Column } from "@/lib/table";
import { cn } from "@/lib/utils";

// The Projects page's table (docs/spec/ui-home.md, The list of projects): one row per project with
// its state, what needs you, its runs going and next up, and its last 7 days. A row opens the project, an onboarding one
// its setup, and has no numbers. On a narrow window it is the list Home shows too.

const NUMBER = "font-mono tabular-nums";

function StatePill({ state }: { state: ProjectState }) {
  return (
    <StatusChip status={PROJECT_STATE_STATUS[state]} size="sm">
      {state}
    </StatusChip>
  );
}

type Row = ProjectSummary;
type Activity = NonNullable<Row["activity"]>;

/** A column of numbers: nothing to show or to sort by for an onboarding project. */
function numbers(
  cell: (summary: Row) => ReactNode,
  sort: (summary: Row) => number | null,
): Pick<Column<Row>, "cell" | "sort"> {
  const onboarding = ({ project }: Row) => project.status === "onboarding";
  return {
    cell: (summary) => (onboarding(summary) ? null : cell(summary)),
    sort: (summary) => (onboarding(summary) ? null : sort(summary)),
  };
}

/** A number of the activity, "…" while it loads. */
function activityNumbers(render: (activity: Activity) => ReactNode, sort: (a: Activity) => number) {
  return numbers(
    ({ activity }) => <span className={NUMBER}>{activity ? render(activity) : "…"}</span>,
    ({ activity }) => (activity ? sort(activity) : null),
  );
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

/** The project's name, the link its row follows. */
function ProjectLink({ project }: { project: ProjectSummary["project"] }) {
  return (
    <Link
      data-row-link
      {...projectLink(project)}
      className="font-heading text-base font-semibold hover:underline"
    >
      {project.name}
    </Link>
  );
}

const COLUMNS: Column<ProjectSummary>[] = [
  {
    id: "project",
    header: "Project",
    cell: ({ project }) => (
      <div className="flex flex-col">
        <ProjectLink project={project} />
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
    ...numbers(
      ({ needsYou }) => (
        <span className={cn(NUMBER, needsYou > 0 ? "font-bold" : "text-ink-muted")}>
          {needsYou}
        </span>
      ),
      ({ needsYou }) => needsYou,
    ),
    align: "right",
  },
  {
    id: "load",
    header: "Running · next",
    ...activityNumbers(
      (a) =>
        [a.running, ...(a.paused > 0 ? [`${String(a.paused)} paused`] : []), a.next_up].join(" · "),
      (a) => a.running,
    ),
    align: "right",
  },
  {
    id: "merged",
    header: "Merged, 7 days",
    ...numbers(
      (summary) => <Merged summary={summary} />,
      ({ activity }) => (activity ? mergedCount(activity) : null),
    ),
  },
  {
    id: "cost",
    header: "Cost, 7 days",
    hint: "The known cost of the runs created in the last 7 days; +? when some steps reported none.",
    ...activityNumbers(
      (a) => <CompactNumber value={a.cost_usd} usd suffix={a.cost_unknown_steps ? " +?" : ""} />,
      (a) => Number(a.cost_usd),
    ),
    align: "right",
  },
];

/** The narrow window's list, `j`/`k` moving through it as through the table. */
function ProjectList({ rows }: { rows: ProjectSummary[] }) {
  const list = useRef<HTMLDivElement>(null);
  useRowKeys("Projects", list);
  return (
    <div ref={list}>
      <ProjectRows summaries={rows} />
    </div>
  );
}

export function ProjectsTable({ rows }: { rows: ProjectSummary[] }) {
  if (useNarrow()) return <ProjectList rows={rows} />;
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
