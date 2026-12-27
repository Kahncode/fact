import { HomeSection } from "@/components/home/section";
import { ProjectCard, ProjectListRow } from "@/components/projects/project-summary";
import { useProjectSummaries } from "@/components/projects/summary";
import { Empty, ErrorState, Loading } from "@/components/states";
import { CARD } from "@/components/ui/surface";
import { useNarrow } from "@/lib/narrow";
import { cn } from "@/lib/utils";

// The user home's Your projects (docs/spec/ui-home.md, Home): its heading opens the list of every project, and each
// card, a row of one list on a narrow window, goes to its project.

export function YourProjects({ summaries }: { summaries: ReturnType<typeof useProjectSummaries> }) {
  const narrow = useNarrow();
  const { projects, summaries: yours } = summaries;
  return (
    <HomeSection
      id="your-projects"
      title="Your projects"
      count={null}
      link={{ to: "/projects" }}
    >
      {projects.isPending && <Loading label="Loading the projects…" />}
      {projects.isError && (
        <ErrorState
          message="Could not load the projects"
          error={projects.error}
          onRetry={() => void projects.refetch()}
        />
      )}
      {projects.data?.length === 0 && (
        <Empty title="No projects yet" sketch="seedling" size="section">
          Room to grow.
        </Empty>
      )}
      {yours.length > 0 && narrow && (
        <ul aria-label="Projects" className={cn(CARD, "divide-y")}>
          {yours.map((summary) => (
            <ProjectListRow key={summary.project.id} summary={summary} />
          ))}
        </ul>
      )}
      {yours.length > 0 && !narrow && (
        <div className="grid grid-cols-[repeat(auto-fill,minmax(16rem,1fr))] gap-3">
          {yours.map((summary) => (
            <ProjectCard key={summary.project.id} summary={summary} />
          ))}
        </div>
      )}
    </HomeSection>
  );
}
