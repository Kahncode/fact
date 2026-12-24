import { Navigate, useLocation } from "@tanstack/react-router";

import { OverviewNeedsYou } from "@/components/home/overview-needs-you";
import { YourProjects } from "@/components/home/your-projects";
import { DeletedNotice } from "@/components/projects/deleted-notice";
import { useProjectSummaries } from "@/components/projects/summary";
import { Page } from "@/components/page";
import { noProjectYet } from "@/lib/factory";

// The user home, Home's Overview (docs/spec/ui-home.md, The user home): what needs you across projects, then your
// projects, each card a link to it. Nothing else: what runs and what finished are on each project. Before there is a
// project of your own, New project instead: creating one is the only thing to do. Deleting a project lands here with
// its name in the history entry (`HistoryState`), shown as a notice until dismissed.

export function UserHome({ onDismissDeleted }: { onDismissDeleted: () => void }) {
  // only this value: reading the whole location would render, so redirect, again on every navigation
  const deletedProject = useLocation({ select: ({ state }) => state.deletedProject });
  const summaries = useProjectSummaries();
  const projects = summaries.projects.data;
  if (projects && noProjectYet(projects)) {
    return <Navigate to="/new/project" state={true} replace />;
  }
  return (
    <Page title="Home">
      {deletedProject && <DeletedNotice project={deletedProject} onDismiss={onDismissDeleted} />}
      <OverviewNeedsYou />
      <YourProjects summaries={summaries} />
    </Page>
  );
}
