import { Outlet, useParams } from "@tanstack/react-router";

import { Header } from "@/components/shell/header";
import { ProjectTabs } from "@/components/shell/project-tabs";
import { useLiveUpdates } from "@/lib/live-updates";

/** The frame every page sits in: the header (with a project's tabs), then the page. Live updates are wired once. */
export function AppShell() {
  useLiveUpdates();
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
