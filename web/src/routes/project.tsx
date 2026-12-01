import { useQuery } from "@tanstack/react-query";
import { Navigate, Outlet, useLocation, useParams } from "@tanstack/react-router";

import { projectsQuery } from "@/api/queries";
import { PausedBanner } from "@/components/home/banners";
import { Page } from "@/components/page";
import { Empty } from "@/components/states";
import { isOnboardingPath } from "@/lib/onboarding";

// A project's pages; their tabs are in the header (`AppShell`), and a paused project's banner tops each of them. Until
// the project is active, every page of it opens its onboarding view, and once it is, the view opens its Home.

export function ProjectLayout() {
  const { project } = useParams({ from: "/projects/$project" });
  const { pathname } = useLocation();
  const projects = useQuery(projectsQuery);
  const known = projects.data?.find((each) => each.name === project);
  if (projects.data && !known) {
    return (
      <Page title="Not found" width="narrow">
        <Empty title={`No project named ${project}`} sketch="signpost" />
      </Page>
    );
  }
  const onboarding = known?.status === "onboarding";
  if (known && onboarding !== isOnboardingPath(pathname)) {
    return onboarding ? (
      <Navigate to="/projects/$project/onboarding" params={{ project }} replace />
    ) : (
      <Navigate to="/projects/$project" params={{ project }} replace />
    );
  }
  return (
    <>
      {known?.paused && <PausedBanner project={project} />}
      <Outlet />
    </>
  );
}
