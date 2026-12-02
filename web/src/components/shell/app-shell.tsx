import { useQuery } from "@tanstack/react-query";
import { Link, Outlet, useLocation, useParams } from "@tanstack/react-router";
import { useState } from "react";

import { projectQuery } from "@/api/queries";
import { Header } from "@/components/shell/header";
import { ProjectTabs } from "@/components/shell/project-tabs";
import { Shortcuts } from "@/components/shell/shortcuts-help";
import { VersionLine } from "@/components/shell/version-line";
import { AccessContext, allowed, useProjectAccess } from "@/lib/access";
import { useDesktopNotifications } from "@/lib/desktop-notifications";
import { usePageLiveUpdates } from "@/lib/live-updates";
import { LOGIN_PATH } from "@/lib/session";

const LOGOMARK_SRCSET = [64, 96, 128, 192, 288]
  .map((size) => `/brand/logomark-${String(size)}.png ${String(size)}w`)
  .join(", ");

/**
 * The frame every page sits in: the header (the logomark beside its two rows, the second a project's tabs), then the
 * page, under the banner of a paused project. Live updates, desktop notifications and the shortcuts that work on every
 * page are wired once; the stream follows the page's topics. The login page has no frame: signed out, there is nothing
 * to show around it. What the viewer may do to the open project is decided here, once, for every component under it
 * (`@/lib/access`): what the viewer's role, or a public view, does not allow is absent or disabled.
 */
export function AppShell() {
  const { pathname } = useLocation();
  return pathname === LOGIN_PATH ? <Outlet /> : <SignedInShell />;
}

function SignedInShell() {
  const { project } = useParams({ strict: false });
  const viewing = useProjectAccess(project);
  // signed out, the stream names the project's topic alone and nothing notifies
  const { signedIn } = allowed(viewing);
  usePageLiveUpdates(!signedIn);
  useDesktopNotifications(signedIn);
  const [help, setHelp] = useState(false);
  // an onboarding project has no tabs: its one page is the onboarding view
  const known = useQuery({ ...projectQuery(project ?? ""), enabled: project !== undefined });
  const onboarding = known.data?.status === "onboarding";
  return (
    <AccessContext value={viewing}>
      <div className="flex min-h-screen flex-col">
        <header className="flex min-h-24 items-stretch border-b bg-paper-raised">
          {/* The logomark spans both rows: the breadcrumb, search and notifications, then a project's tabs. The header is
            as tall on every page (96 px, `min-h-24`), the tab row left empty where there is no project, so the page
            below never moves; the logomark fills its square cell edge to edge. It is painted on the page's paper, so
            its cell takes the page's shade and runs into the page below (over the header's bottom border), the
            header's raised paper starting at its right edge. */}
          <div className="relative z-10 -mb-px w-24 shrink-0 border-r bg-paper">
            <Link to="/" className="absolute inset-0" aria-label="fact home">
              {/* Pre-scaled with Lanczos (scripts/logomark_sizes.py): the browser shrinking the 1024 px source aliases. */}
              <img
                src="/brand/logomark-96.png"
                srcSet={LOGOMARK_SRCSET}
                sizes="96px"
                alt=""
                className="size-full object-cover"
              />
            </Link>
          </div>
          <div className="flex min-w-0 flex-1 flex-col px-4 sm:px-6">
            <Header
              onHelp={() => {
                setHelp(true);
              }}
            />
            {project && !onboarding && <ProjectTabs project={project} />}
          </div>
        </header>
        <Outlet />
        <Shortcuts project={project} open={help} onOpenChange={setHelp} />
        <VersionLine />
      </div>
    </AccessContext>
  );
}
