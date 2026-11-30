import { Link, Outlet, useLocation, useParams } from "@tanstack/react-router";
import { useState } from "react";

import { Header } from "@/components/shell/header";
import { ProjectTabs } from "@/components/shell/project-tabs";
import { Shortcuts } from "@/components/shell/shortcuts-help";
import { VersionLine } from "@/components/shell/version-line";
import { useDesktopNotifications } from "@/lib/desktop-notifications";
import { usePageLiveUpdates } from "@/lib/live-updates";
import { LOGIN_PATH } from "@/lib/session";
import { cn } from "@/lib/utils";

const LOGOMARK_SRCSET = [64, 96, 128, 192, 288]
  .map((size) => `/brand/logomark-${String(size)}.png ${String(size)}w`)
  .join(", ");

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
  const [help, setHelp] = useState(false);
  return (
    <div className="flex min-h-screen flex-col">
      <header className="flex items-stretch border-b bg-paper-raised">
        {/* The logomark spans both rows: the breadcrumb, search and notifications, then a project's tabs. It fills its
            square cell edge to edge, as wide as the header is tall (52 px for the top row alone, 96 px with the tabs):
            the image covers whatever height the rows stretch the cell to. It is painted on the page's paper, so its
            cell takes the page's shade and runs into the page below (over the header's bottom border), the header's
            raised paper starting at its right edge. */}
        <div
          className={cn(
            "relative z-10 -mb-px shrink-0 border-r bg-paper",
            project ? "w-24" : "w-13",
          )}
        >
          <Link to="/" className="absolute inset-0" aria-label="fact home">
            {/* Pre-scaled with Lanczos (scripts/logomark_sizes.py): the browser shrinking the 1024 px source aliases. */}
            <img
              src="/brand/logomark-96.png"
              srcSet={LOGOMARK_SRCSET}
              sizes={project ? "96px" : "52px"}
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
          {project && <ProjectTabs project={project} />}
        </div>
      </header>
      <Outlet />
      <Shortcuts project={project} open={help} onOpenChange={setHelp} />
      <VersionLine />
    </div>
  );
}
