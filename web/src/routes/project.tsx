import { useQuery } from "@tanstack/react-query";
import { Outlet, useParams } from "@tanstack/react-router";

import { projectsQuery } from "@/api/queries";
import { Page } from "@/components/page";
import { Empty } from "@/components/states";

// A project's pages; their tabs are in the header (`AppShell`). Placeholders until the pages exist (M4c).

export function ProjectLayout() {
  const { project } = useParams({ from: "/$project" });
  const projects = useQuery(projectsQuery);
  if (projects.data && !projects.data.some((known) => known.name === project)) {
    return (
      <Page title="Not found">
        <Empty title={`No project named ${project}`} />
      </Page>
    );
  }
  return <Outlet />;
}

export function ProjectTabPage({ title }: { title: string }) {
  return (
    <Page title={title}>
      <Empty title="Nothing here yet">This page is still being built.</Empty>
    </Page>
  );
}
