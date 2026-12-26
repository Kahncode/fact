import { useQuery } from "@tanstack/react-query";
import { Navigate, Outlet, useLocation, useParams } from "@tanstack/react-router";

import { useCatchUp } from "@/api/catch-up";
import { projectQuery } from "@/api/queries";
import { Refusal } from "@/api/refusal";
import {
  DemoBanner,
  ProblemBanner,
  PublicViewBanner,
  ViewerBanner,
} from "@/components/home/banners";
import { Page } from "@/components/page";
import { Empty, ErrorState } from "@/components/states";
import { useAllowed, type Allowed } from "@/lib/access";
import { EDIT_CHAT } from "@/lib/chats";
import { currentDemo } from "@/lib/demo";
import { isOnboardingPath } from "@/lib/onboarding";

// A project's pages; their tabs are in the header (`AppShell`), and the banners of its most severe problem and of a
// public view top each of them. Until the project is live, every page of it opens its setup, whose last step, Connect a
// runner, stays there once it is. A page the viewer is not allowed (`@/lib/access`: a viewer's onboarding, a member's Settings
// and AI edit) opens its Home; the Inbox is every reader's, read only for a viewer.

/** The pages not every viewer has, with what the viewer must be allowed to open each. */
const GUARDED = new Map<string, keyof Pick<Allowed, "admin" | "onboarding">>([
  ["settings", "admin"],
  [`chats/${EDIT_CHAT}`, "admin"],
  ["onboarding", "onboarding"],
]);

/** Whether the viewer may open `pathname`, a page of the project. */
function mayOpen(pathname: string, allowed: Allowed): boolean {
  const page = /^\/projects\/[^/]+\/(chats\/[^/]+|[^/]+)\/?$/.exec(pathname)?.[1];
  const needs = page === undefined ? undefined : GUARDED.get(page);
  return needs === undefined || allowed[needs];
}

/** Whether `pathname` is a page of `project`. */
function isPageOf(project: string, pathname: string): boolean {
  const base = `/projects/${encodeURIComponent(project)}`;
  return pathname === base || pathname.startsWith(`${base}/`);
}

export function ProjectLayout() {
  const { project } = useParams({ from: "/projects/$project" });
  const { pathname } = useLocation();
  const known = useQuery(projectQuery(project));
  const allowed = useAllowed();
  useCatchUp(project, known.data?.quiet === true && known.data.name === project && allowed.write);
  if (known.error instanceof Refusal && known.error.status === 404) {
    return (
      <Page title="Not found" width="narrow">
        <Empty title={`No project named ${project}`} sketch="signpost" size="page">
          Never heard of it.
        </Empty>
      </Page>
    );
  }
  if (known.isError && !known.data) {
    return (
      <Page title={project} width="narrow">
        <ErrorState
          message={`Could not load project ${project}`}
          error={known.error}
          onRetry={() => void known.refetch()}
        />
      </Page>
    );
  }
  // While a navigation to another project is pending, the location is already its path: no redirect from that
  const data = known.data;
  const settled = data && isPageOf(project, pathname);
  if (settled && !mayOpen(pathname, allowed)) {
    return <Navigate to="/projects/$project" params={{ project }} replace />;
  }
  if (settled && allowed.write) {
    if (data.status === "onboarding" && !isOnboardingPath(pathname)) {
      return <Navigate to="/projects/$project/onboarding" params={{ project }} replace />;
    }
  }
  return (
    <>
      {data &&
        allowed.banner === "public" &&
        (currentDemo() ? <DemoBanner /> : <PublicViewBanner />)}
      {data && allowed.banner === "reader" && <ViewerBanner />}
      {/* the setup's page has none: its last step is Connect a runner, the banner's own action */}
      {data?.status === "active" && !isOnboardingPath(pathname) && (
        <ProblemBanner project={project} />
      )}
      <Outlet />
    </>
  );
}
