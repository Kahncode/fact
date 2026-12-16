import { Navigate } from "@tanstack/react-router";

import { YourProjects } from "@/components/home/your-projects";
import { Inbox } from "@/components/inbox/inbox";
import { DeletedNotice } from "@/components/projects/deleted-notice";
import { useProjectSummaries } from "@/components/projects/summary";
import { Page } from "@/components/page";
import { Heading } from "@/components/ui/heading";
import { noProjectYet } from "@/lib/factory";

// The user home (docs/spec/11-ui-and-notifications.md, Home): your projects, each card a link to it, then your inbox
// across projects,; each row names its project. Nothing else: what runs and what finished are on each project.
// Before there is a project of your own, New project instead: creating one is the only thing to do.
// Deleting a project lands here with `?deleted=<project>`, shown as a notice until dismissed.

export interface HomeSearch {
  item?: number;
  deleted?: string;
}

export function UserHome({
  search,
  onSearch,
}: {
  search: HomeSearch;
  onSearch: (search: HomeSearch) => void;
}) {
  const { item, deleted } = search;
  const summaries = useProjectSummaries();
  const projects = summaries.projects.data;
  if (projects && noProjectYet(projects)) {
    return <Navigate to="/new/project" search={{ deleted }} replace />;
  }
  return (
    <Page title="Home">
      {deleted && (
        <DeletedNotice
          project={deleted}
          onDismiss={() => {
            onSearch(item !== undefined ? { item } : {});
          }}
        />
      )}
      <YourProjects summaries={summaries} />
      <section aria-labelledby="home-inbox" className="flex flex-col gap-3">
        <Heading id="home-inbox" level="section">
          Inbox
        </Heading>
        <Inbox
          showProject
          selected={item}
          onSelect={(id) => {
            onSearch(id !== undefined ? { item: id } : {});
          }}
        />
      </section>
    </Page>
  );
}
