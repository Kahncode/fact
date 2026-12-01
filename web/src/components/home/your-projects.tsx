import { Link } from "@tanstack/react-router";

import { ProjectCard } from "@/components/projects/project-summary";
import { useProjectSummaries, type ProjectSummary } from "@/components/projects/summary";
import { Empty, ErrorState, Loading } from "@/components/states";
import { Segmented } from "@/components/ui/segmented";

// The user home's Your projects and its inbox's project chips (docs/spec/11-ui-and-notifications.md, Home). A card
// goes to its project; a chip filters the inbox below and goes nowhere, so the two never share a control.

export function YourProjects({ summaries }: { summaries: ReturnType<typeof useProjectSummaries> }) {
  const { projects } = summaries;
  return (
    <section aria-labelledby="your-projects" className="flex flex-col gap-3">
      <div className="flex items-baseline justify-between gap-3">
        <h2 id="your-projects" className="text-xl font-semibold">
          Your projects
        </h2>
        <Link to="/projects" className="text-sm font-medium text-sage-ink hover:underline">
          All projects →
        </Link>
      </div>
      {projects.isPending && <Loading label="Loading the projects…" />}
      {projects.isError && (
        <ErrorState
          message="Could not load the projects."
          onRetry={() => void projects.refetch()}
        />
      )}
      {projects.data?.length === 0 && (
        <Empty title="No projects yet" sketch="seedling">
          Add one from <Link to="/projects">All projects</Link>.
        </Empty>
      )}
      {summaries.summaries.length > 0 && (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(16rem,1fr))] gap-3">
          {summaries.summaries.map((summary) => (
            <ProjectCard key={summary.project.id} summary={summary} />
          ))}
        </div>
      )}
    </section>
  );
}

const ALL = "";

/** The inbox's project filter: All, then each project with how many of its tasks need you. */
export function ProjectChips({
  summaries,
  value,
  onChange,
}: {
  summaries: readonly ProjectSummary[];
  value: string | undefined;
  onChange: (project: string | undefined) => void;
}) {
  if (summaries.length < 2) return null;
  const total = summaries.reduce((sum, summary) => sum + summary.needsYou, 0);
  const segments = [
    { id: ALL, label: "All", count: total },
    ...summaries.map(({ project, needsYou }) => ({
      id: project.name,
      label: project.name,
      count: needsYou,
    })),
  ];
  return (
    <Segmented
      label="Project"
      segments={segments}
      value={value ?? ALL}
      onChange={(id) => {
        onChange(id === ALL ? undefined : id);
      }}
    />
  );
}
