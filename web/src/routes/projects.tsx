import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import { projectsQuery } from "@/api/queries";
import { Page } from "@/components/page";
import { Empty, ErrorState, Loading } from "@/components/states";

// Placeholder until the Projects page exists (M4c): each project's name, linking to it.
export function ProjectsPage() {
  const projects = useQuery(projectsQuery);
  return (
    <Page title="Projects">
      {projects.isPending && <Loading label="Loading projects…" />}
      {projects.isError && (
        <ErrorState
          message="Could not load the projects."
          onRetry={() => void projects.refetch()}
        />
      )}
      {projects.data?.length === 0 && <Empty title="No projects yet" />}
      {projects.data && projects.data.length > 0 && (
        <ul aria-label="Projects" className="flex flex-col divide-y rounded-md border bg-card">
          {projects.data.map((project) => (
            <li key={project.id} className="flex flex-wrap items-baseline gap-x-3 px-4 py-3">
              <Link
                to="/$project"
                params={{ project: project.name }}
                className="font-medium hover:underline"
              >
                {project.name}
              </Link>
              <code className="text-sm text-muted-foreground">{project.home_repo}</code>
            </li>
          ))}
        </ul>
      )}
    </Page>
  );
}
