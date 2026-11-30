import { Link, Outlet, useLocation, useParams } from "@tanstack/react-router";

import { Header } from "@/components/shell/header";
import { ProjectTabs } from "@/components/shell/project-tabs";
import { Shortcuts } from "@/components/shell/shortcuts-help";
import { useDesktopNotifications } from "@/lib/desktop-notifications";
import { usePageLiveUpdates } from "@/lib/live-updates";
import { LOGIN_PATH } from "@/lib/session";

/**
 * The frame every page sits in: the header (the logomark beside its two rows, the second a project's tabs), then the
 * page, under the banner of a paused project. Live updates, desktop notifications and the shortcuts that work on every
 * page are wired once; the stream follows the page's topics. The login page has no frame: signed out, there is nothing
 * to show around it.
 */
export function AppShell() {
  const { pathname } = useLocation();
  return pathname === LOGIN_PATH ? <Outlet /> : <SignedInShell />;
}

function SignedInShell() {
  usePageLiveUpdates();
  useDesktopNotifications();
  const { project } = useParams({ strict: false });
  return (
    <div className="flex min-h-screen flex-col">
      <header className="flex items-stretch border-b bg-paper-raised">
        {/* The logomark spans both rows: the breadcrumb, search and notifications, then a project's tabs. Its image is
            painted on the page's paper, so its cell takes the page's shade and runs into the page below (over the
            header's bottom border), the header's raised paper starting at its right edge. */}
        <div className="relative z-10 -mb-px flex shrink-0 items-center border-r bg-paper px-3 sm:px-4">
          <Link to="/" className="rounded-full py-2" aria-label="fact home">
            <img
              src="/brand/logomark.png"
              alt=""
              className={project ? "size-12 rounded-full sm:size-15" : "size-11 rounded-full"}
            />
          </Link>
        </div>
        <div className="flex min-w-0 flex-1 flex-col px-4 sm:px-6">
          <Header />
          {project && <ProjectTabs project={project} />}
        </div>
      </header>
      <Outlet />
      <Shortcuts project={project} />
    </div>
  );
}
