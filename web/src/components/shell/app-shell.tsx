import { Outlet, useParams } from "@tanstack/react-router";

import { Header } from "@/components/shell/header";
import { ProjectTabs } from "@/components/shell/project-tabs";
import { Shortcuts } from "@/components/shell/shortcuts-help";
import { useDesktopNotifications } from "@/lib/desktop-notifications";
import { usePageLiveUpdates } from "@/lib/live-updates";

/**
 * The frame every page sits in: the header (with a project's tabs), then the page. Live updates, desktop
 * notifications and the shortcuts that work on every page are wired once; the stream follows the page's topics.
 */
export function AppShell() {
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
