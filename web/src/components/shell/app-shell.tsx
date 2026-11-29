import { Outlet, useParams } from "@tanstack/react-router";

import { Header } from "@/components/shell/header";
import { ProjectTabs } from "@/components/shell/project-tabs";
import { useDesktopNotifications } from "@/lib/desktop-notifications";
import { useLiveUpdates } from "@/lib/live-updates";

/** The frame every page sits in: the header (with a project's tabs), then the page. Live updates and desktop notifications are wired once. */
export function AppShell() {
  useLiveUpdates();
  useDesktopNotifications();
  const { project } = useParams({ strict: false });
  return (
    <div className="flex min-h-screen flex-col">
      <header className="border-b bg-paper-raised">
        <Header />
        {project && <ProjectTabs project={project} />}
      </header>
      <Outlet />
    </div>
  );
}
