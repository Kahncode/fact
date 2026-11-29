import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { projectUnresolvedQuery, projectWeekQuery, projectsQuery } from "@/api/queries";
import { Page } from "@/components/page";
import { Empty, ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { formatUsd } from "@/lib/format";

// `/projects` (docs/spec/11-ui-and-notifications.md, Projects and New project): every project with its unresolved
// notifications and its numbers over the last 7 days; New project onboards another.

const NUMBER = "px-3 py-2 text-right font-mono font-semibold tabular-nums";

function Unresolved({ project }: { project: string }) {
  const count = useQuery(projectUnresolvedQuery(project));
  return (
    <td className={NUMBER} aria-label={`Unresolved of ${project}`}>
      {count.isError ? "?" : (count.data ?? "…")}
    </td>
  );
}

function failedRuns(insights: Schemas["ProjectInsights"]) {
  return insights.days.reduce((sum, day) => sum + day.failed, 0);
}

function Week({ project }: { project: string }) {
  const week = useQuery(projectWeekQuery(project));
  const cells: [string, string][] = week.data
    ? [
        ["Runs", String(week.data.runs)],
        ["Tasks done", String(week.data.tasks_done)],
        ["Failed", String(failedRuns(week.data))],
        ["Cost", formatUsd(week.data.cost_usd)],
      ]
    : ["Runs", "Tasks done", "Failed", "Cost"].map((name) => [name, week.isError ? "?" : "…"]);
  return cells.map(([name, value]) => (
    <td key={name} className={NUMBER} aria-label={`${name} of ${project}`}>
      {value}
    </td>
  ));
}

function ProjectRow({ project }: { project: Schemas["ProjectOut"] }) {
  return (
    <tr className="border-t">
      <td className="px-3 py-2">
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
      </td>
      <Unresolved project={project.name} />
      <Week project={project.name} />
    </tr>
  );
}

function ProjectsTable({ projects }: { projects: Schemas["ProjectOut"][] }) {
  const heads = ["Unresolved", "Runs", "Tasks done", "Failed", "Cost"];
  return (
    <div className="relative overflow-x-auto rounded-md border bg-card">
      <table aria-label="Projects" className="w-full text-sm">
        <thead className="text-muted-foreground">
          <tr>
            <th className="px-3 py-2 text-left font-normal">Project</th>
            {heads.map((head, i) => (
              <th key={head} className="px-3 py-2 text-right font-normal">
                {head}
                {i > 0 && <span className="sr-only"> in the last 7 days</span>}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {projects.map((project) => (
            <ProjectRow key={project.id} project={project} />
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ProjectsPage() {
  const projects = useQuery(projectsQuery);
  return (
    <Page title="Projects">
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <p className="text-sm text-muted-foreground">
          Runs, tasks done, failures and cost over the last 7 days.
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
