import { useQuery } from "@tanstack/react-query";
import { Link, Outlet, useLocation, useParams } from "@tanstack/react-router";
import { useState } from "react";

import { projectQuery } from "@/api/queries";
import { PencilImage } from "@/components/pencil-image";
import { Analytics } from "@/components/shell/analytics";
import { HaltBanner } from "@/components/shell/halt-banner";
import { Header } from "@/components/shell/header";
import { HomeTabs } from "@/components/shell/home-tabs";
import { NewVersionBanner } from "@/components/shell/new-version-banner";
import { UpgradeBanner } from "@/components/shell/upgrade-banner";
import { ProjectTabs } from "@/components/shell/project-tabs";
import { Shortcuts } from "@/components/shell/shortcuts-help";
import { VersionLine } from "@/components/shell/version-line";
import { AccessContext, allowed, useProjectAccess } from "@/lib/access";
import { useDesktopNotifications } from "@/lib/desktop-notifications";
import { usePageLiveUpdates } from "@/lib/live-updates";
import { ADMIN_LOGIN_PATH, LOGIN_PATH } from "@/lib/session";

/**
 * The frame every page sits in: the header (the logomark beside its two rows, the second a project's tabs or Home's), then the
 * page, under the banner of a new version deployed, of a halted factory and of an upgrading one (every page), and of a paused project. Live updates, desktop notifications and the shortcuts that work on every
 * page are wired once; the stream follows the page's topics. The login page has no frame: signed out, there is nothing
 * to show around it. What the viewer may do to the open project is decided here, once, for every component under it
 * (`@/lib/access`): what the viewer's role, or a public view, does not allow is absent or disabled.
 */
/** The paths of Home's tabs, Overview and Chats: the header's tab row shows Home's tabs on them. */
const HOME_TABS = new Set(["/", "/chats"]);
/** The pages without the frame: signed out, the two login pages show nothing around them. */
const FRAMELESS = new Set([LOGIN_PATH, ADMIN_LOGIN_PATH]);

export function AppShell() {
  const { pathname } = useLocation();
  return (
    <>
      <Analytics />
      {FRAMELESS.has(pathname) ? <Outlet /> : <SignedInShell />}
    </>
  );
}

function SignedInShell() {
  const { project } = useParams({ strict: false });
  const { pathname } = useLocation();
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
            below never moves; the logomark sits in its square cell with a 12 px margin. It is drawn from its masks in `ink` and
            `sage` (`PencilImage`), so it sits on the header's own paper with no cell of its own. */}
          <div className="relative w-24 shrink-0">
            <Link to="/" className="absolute inset-0 p-3" aria-label="fact home">
              <PencilImage name="logomark" className="size-full" />
            </Link>
          </div>
          <div className="flex min-w-0 flex-1 flex-col px-4 sm:px-6">
            <Header
              onHelp={() => {
                setHelp(true);
              }}
            />
            {project && !onboarding && <ProjectTabs project={project} />}
            {!project && HOME_TABS.has(pathname) && <HomeTabs />}
          </div>
        </header>
        <NewVersionBanner />
        {signedIn && <HaltBanner />}
        {signedIn && <UpgradeBanner />}
        <Outlet />
        <Shortcuts project={project} open={help} onOpenChange={setHelp} />
        <VersionLine />
      </div>
    </AccessContext>
  );
}
