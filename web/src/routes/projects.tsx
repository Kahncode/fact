import { useQueries, useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { projectUnresolvedQuery, projectWeekQuery, projectsQuery } from "@/api/queries";
import { DataTable } from "@/components/data-table";
import { Page } from "@/components/page";
import { Empty, ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { formatUsd } from "@/lib/format";
import type { Column } from "@/lib/table";

// `/projects` (docs/spec/11-ui-and-notifications.md, Projects and New project): every project with its unresolved
// notifications and its numbers over the last 7 days; New project onboards another. A row opens the project.

interface Row {
  project: Schemas["ProjectOut"];
  unresolved: number | undefined;
  week: Schemas["ProjectInsights"] | undefined;
  failed: boolean; // a number could not be read
}

function failedRuns(insights: Schemas["ProjectInsights"]) {
  return insights.days.reduce((sum, day) => sum + day.failed, 0);
}

/** A number of the row, labelled for the project, while it loads ("…") or once it failed ("?"). */
function figure(name: string, value: (row: Row) => string | undefined): Column<Row> {
  return {
    id: name,
    header: name,
    cell: (row) => (
      <span aria-label={`${name} of ${row.project.name}`}>
        {value(row) ?? (row.failed ? "?" : "…")}
      </span>
    ),
    sort: (row) => {
      const shown = value(row);
      return shown === undefined ? null : Number(shown.replace(/[$,]/g, ""));
    },
    align: "right",
    className: "font-mono font-semibold tabular-nums",
  };
}

const COLUMNS: Column<Row>[] = [
  {
    id: "project",
    header: "Project",
    cell: ({ project }) => (
      <div className="flex flex-wrap items-baseline gap-x-3">
        <Link
          data-row-link
          to="/$project"
          params={{ project: project.name }}
          className="font-medium hover:underline"
        >
          {project.name}
        </Link>
        <code className="text-sm text-muted-foreground">{project.home_repo}</code>
        {project.paused && <span className="text-sm text-status-waiting">paused</span>}
      </div>
    ),
    sort: ({ project }) => project.name,
  },
  figure("Unresolved", (row) => row.unresolved?.toString()),
  figure("Runs", (row) => row.week?.runs.toString()),
  figure("Tasks done", (row) => row.week?.tasks_done.toString()),
  figure("Failed", (row) => (row.week ? String(failedRuns(row.week)) : undefined)),
  figure("Total cost", (row) => (row.week ? formatUsd(row.week.cost_usd) : undefined)),
];

function ProjectsTable({ projects }: { projects: Schemas["ProjectOut"][] }) {
  const unresolved = useQueries({
    queries: projects.map((project) => projectUnresolvedQuery(project.name)),
  });
  const weeks = useQueries({ queries: projects.map((project) => projectWeekQuery(project.name)) });
  const rows = projects.map((project, at): Row => ({
    project,
    unresolved: unresolved[at]?.data,
    week: weeks[at]?.data,
    failed: unresolved[at]?.isError === true || weeks[at]?.isError === true,
  }));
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

export function ProjectsPage() {
  const projects = useQuery(projectsQuery);
  return (
    <Page title="Projects" width="narrow">
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <p className="text-sm text-muted-foreground">
          Runs, tasks done, failures and total cost over the last 7 days.
        </p>
        <Button asChild>
          <Link to="/projects/new">New project</Link>
        </Button>
      </div>
      {projects.isPending && <Loading label="Loading projects…" />}
      {projects.isError && (
        <ErrorState
          message="Could not load the projects."
          onRetry={() => void projects.refetch()}
        />
      )}
      {projects.data?.length === 0 && (
        <Empty title="No projects yet">Register one with New project.</Empty>
      )}
      {projects.data && projects.data.length > 0 && <ProjectsTable projects={projects.data} />}
    </Page>
  );
}
