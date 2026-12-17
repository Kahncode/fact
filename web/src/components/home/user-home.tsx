import { Navigate, useLocation } from "@tanstack/react-router";

import { YourProjects } from "@/components/home/your-projects";
import { Inbox } from "@/components/inbox/inbox";
import { DeletedNotice } from "@/components/projects/deleted-notice";
import { useProjectSummaries } from "@/components/projects/summary";
import { Page } from "@/components/page";
import { Heading } from "@/components/ui/heading";
import { noProjectYet } from "@/lib/factory";

// The user home (docs/spec/ui-home.md, Home): your projects, each card a link to it, then your inbox
// across projects; each row names its project. Nothing else: what runs and what finished are on each project.
// Before there is a project of your own, New project instead: creating one is the only thing to do.
// Deleting a project lands here with its name in the history entry (`HistoryState`), shown as a notice until dismissed.

export interface HomeSearch {
  item?: number;
}

export function UserHome({
  search,
  onSearch,
}: {
  search: HomeSearch;
  onSearch: (search: HomeSearch) => void;
}) {
  const { item } = search;
  // only this value: reading the whole location would render, so redirect, again on every navigation
  const deletedProject = useLocation({ select: ({ state }) => state.deletedProject });
  const summaries = useProjectSummaries();
  const projects = summaries.projects.data;
  if (projects && noProjectYet(projects)) {
    return <Navigate to="/new/project" state={true} replace />;
  }
  return (
    <Page title="Home">
      {deletedProject && (
        <DeletedNotice
          project={deletedProject}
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
