import { Outlet, useLocation, useParams } from "@tanstack/react-router";

import { Header } from "@/components/shell/header";
import { ProjectTabs } from "@/components/shell/project-tabs";
import { Shortcuts } from "@/components/shell/shortcuts-help";
import { useDesktopNotifications } from "@/lib/desktop-notifications";
import { usePageLiveUpdates } from "@/lib/live-updates";
import { LOGIN_PATH } from "@/lib/session";

/**
 * The frame every page sits in: the header (with a project's tabs), then the page. Live updates, desktop
 * notifications and the shortcuts that work on every page are wired once; the stream follows the page's topics. The
 * login page has no frame: signed out, there is nothing to show around it.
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
      <header className="border-b bg-paper-raised">
        <Header />
        {project && <ProjectTabs project={project} />}
      </header>
      <Outlet />
      <Shortcuts project={project} />
    </div>
  );
}
