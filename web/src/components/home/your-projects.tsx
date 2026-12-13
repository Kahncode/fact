import { Link } from "@tanstack/react-router";

import { ProjectCard } from "@/components/projects/project-summary";
import { useProjectSummaries } from "@/components/projects/summary";
import { Empty, ErrorState, Loading } from "@/components/states";
import { Section } from "@/components/ui/heading";
import { isFactory } from "@/lib/factory";

// The user home's Your projects (docs/spec/11-ui-and-notifications.md, Home): each card goes to its project. The
// factory project has no card: it is the switcher's and All projects', never Home's.

export function YourProjects({ summaries }: { summaries: ReturnType<typeof useProjectSummaries> }) {
  const { projects } = summaries;
  const yours = summaries.summaries.filter((summary) => !isFactory(summary.project.name));
  return (
    <Section
      id="your-projects"
      title="Your projects"
      actions={
        <Link to="/projects" className="text-sm font-medium text-sage-ink hover:underline">
          All projects →
        </Link>
      }
    >
      {projects.isPending && <Loading label="Loading the projects…" />}
      {projects.isError && (
        <ErrorState
          message="Could not load the projects."
          onRetry={() => void projects.refetch()}
        />
      )}
      {projects.data?.length === 0 && (
        <Empty title="No projects yet" sketch="seedling">
          Room to grow.
        </Empty>
      )}
      {yours.length > 0 && (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(16rem,1fr))] gap-3">
          {yours.map((summary) => (
            <ProjectCard key={summary.project.id} summary={summary} />
          ))}
        </div>
      )}
    </Section>
  );
}
