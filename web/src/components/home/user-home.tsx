import { ProjectChips, YourProjects } from "@/components/home/your-projects";
import { Inbox } from "@/components/inbox/inbox";
import { useProjectSummaries } from "@/components/projects/summary";
import { Page } from "@/components/page";

// The user home (docs/spec/11-ui-and-notifications.md, Home): your projects, each card a link to it, then your inbox
// across projects, filtered by project from its chips. Nothing else: what runs and what finished are on each project.

export interface HomeSearch {
  item?: number;
  project?: string;
}

export function UserHome({
  search,
  onSearch,
}: {
  search: HomeSearch;
  onSearch: (search: HomeSearch) => void;
}) {
  const { item, project } = search;
  const summaries = useProjectSummaries();
  return (
    <Page title="Home">
      <YourProjects summaries={summaries} />
      <section aria-labelledby="home-inbox" className="flex flex-col gap-3">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <h2 id="home-inbox" className="text-xl font-semibold">
            Inbox
          </h2>
          <ProjectChips
            summaries={summaries.summaries}
            value={project}
            onChange={(picked) => {
              onSearch(picked ? { project: picked } : {});
            }}
          />
        </div>
        <Inbox
          project={project}
          selected={item}
          onSelect={(id) => {
            onSearch({ ...(project && { project }), ...(id !== undefined && { item: id }) });
          }}
        />
      </section>
    </Page>
  );
}
