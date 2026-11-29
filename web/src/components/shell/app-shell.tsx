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
      <header className="flex items-center gap-3 border-b bg-paper-raised px-4 sm:gap-4 sm:px-6">
        {/* The logomark spans both rows: the breadcrumb, search and notifications, then a project's tabs. */}
        <Link to="/" className="shrink-0 rounded-full py-2" aria-label="fact home">
          <img
            src="/brand/logomark.png"
            alt=""
            className={project ? "size-12 rounded-full sm:size-15" : "size-11 rounded-full"}
          />
        </Link>
        <div className="flex min-w-0 flex-1 flex-col">
          <Header />
          {project && <ProjectTabs project={project} />}
        </div>
      </header>
      <Outlet />
      <Shortcuts project={project} />
    </div>
  );
}
