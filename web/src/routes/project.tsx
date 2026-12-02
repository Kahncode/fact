import { useQuery } from "@tanstack/react-query";
import { Navigate, Outlet, useLocation, useParams } from "@tanstack/react-router";

import { projectQuery } from "@/api/queries";
import { PausedBanner, PublicViewBanner } from "@/components/home/banners";
import { Page } from "@/components/page";
import { Empty } from "@/components/states";
import { useReadOnly } from "@/lib/access";
import { isOnboardingPath } from "@/lib/onboarding";

// A project's pages; their tabs are in the header (`AppShell`), and the banners of a paused project and of a public
// view top each of them. Until the project is active, every page of it opens its onboarding view, and once it is, the
// view opens its Home. A viewer who only reads it (`@/lib/access`) has no Inbox, Settings or onboarding: those open its
// Home.

/** The pages a `read` viewer has not: its Inbox, its Settings, its onboarding view. */
const NOT_PUBLIC = /^\/projects\/[^/]+\/(inbox|settings|onboarding)\/?$/;

export function ProjectLayout() {
  const { project } = useParams({ from: "/projects/$project" });
  const { pathname } = useLocation();
  const known = useQuery(projectQuery(project));
  const readOnly = useReadOnly();
  if (known.isError) {
    return (
      <Page title="Not found" width="narrow">
        <Empty title={`No project named ${project}`} sketch="signpost" />
      </Page>
    );
  }
  const data = known.data;
  if (data && readOnly) {
    if (NOT_PUBLIC.test(pathname)) {
      return <Navigate to="/projects/$project" params={{ project }} replace />;
    }
  } else if (data) {
    const onboarding = data.status === "onboarding";
    if (onboarding !== isOnboardingPath(pathname)) {
      return onboarding ? (
        <Navigate to="/projects/$project/onboarding" params={{ project }} replace />
      ) : (
        <Navigate to="/projects/$project" params={{ project }} replace />
      );
    }
  }
  return (
    <>
      {data && readOnly && <PublicViewBanner />}
      {data?.paused && <PausedBanner project={project} />}
      <Outlet />
    </>
  );
}
