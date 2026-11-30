import { useQuery } from "@tanstack/react-query";
import { Outlet, useParams } from "@tanstack/react-router";

import { projectsQuery } from "@/api/queries";
import { PausedBanner } from "@/components/home/banners";
import { Page } from "@/components/page";
import { Empty } from "@/components/states";

// A project's pages; their tabs are in the header (`AppShell`), and a paused project's banner tops each of them.

export function ProjectLayout() {
  const { project } = useParams({ from: "/projects/$project" });
  const projects = useQuery(projectsQuery);
  if (projects.data && !projects.data.some((known) => known.name === project)) {
    return (
      <Page title="Not found" width="narrow">
        <Empty title={`No project named ${project}`} />
      </Page>
    );
  }
  const paused = projects.data?.find((known) => known.name === project)?.paused;
  return (
    <>
      {paused && <PausedBanner project={project} />}
      <Outlet />
    </>
  );
}
