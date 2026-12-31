import { useQuery } from "@tanstack/react-query";
import { Link, Outlet, useLocation, useParams } from "@tanstack/react-router";
import { useEffect, useState } from "react";

import { projectQuery } from "@/api/queries";
import { PencilImage } from "@/components/pencil-image";
import { ChatPopup } from "@/components/chats/chat-popup";
import { ReadyCards } from "@/components/chats/ready-cards";
import { Analytics } from "@/components/shell/analytics";
import { BottomBar } from "@/components/shell/bottom-bar";
import { HaltBanner } from "@/components/shell/halt-banner";
import { Header } from "@/components/shell/header";
import { HomeTabs } from "@/components/shell/home-tabs";
import { NarrowHeader } from "@/components/shell/narrow-header";
import { NewVersionBanner } from "@/components/shell/new-version-banner";
import { UpgradeBanner } from "@/components/shell/upgrade-banner";
import { ProjectTabs } from "@/components/shell/project-tabs";
import { Shortcuts } from "@/components/shell/shortcuts-help";
import { HOME_TABS } from "@/components/shell/tabs";
import { VersionLine } from "@/components/shell/version-line";
import { AccessContext, allowed, useProjectAccess } from "@/lib/access";
import { useSayInView } from "@/lib/in-view";
import { usePageLiveUpdates } from "@/lib/live-updates";
import { NarrowFrameContext, rememberLocation, useNarrow, type NarrowFrame } from "@/lib/narrow";
import { useNotifiedDevice } from "@/lib/notified-device";
import { useReadyChats } from "@/lib/ready-chats";
import { ADMIN_LOGIN_PATH, LOGIN_PATH } from "@/lib/session";

/**
 * The frame every page sits in: the header (the logomark beside its two rows, the second a project's tabs or Home's), then the
 * page, under the banner of a new version deployed, of a halted factory and of an upgrading one (every page), and of a paused project. Live updates, this device's notifications and the shortcuts that work on every
 * page are wired once; the stream follows the page's topics. The login page has no frame: signed out, there is nothing
 * to show around it. What the viewer may do to the open project is decided here, once, for every component under it
 * (`@/lib/access`): what the viewer's role, or a public view, does not allow is absent or disabled. Below `lg` the
 * frame is the narrow layout's (docs/design/patterns.md, The narrow layout): a one-row header, the bottom bar with the
 * tabs, and the version in the user menu; a page says it is a detail, or hides the bottom bar, with `useNarrowFrame`.
 */
/** The paths of Home's tabs: the header's tab row shows them there. */
const HOME_PATHS: ReadonlySet<string> = new Set(HOME_TABS.map((tab) => tab.to));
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

/** The header from `lg`: the logomark beside its two rows, the second a project's tabs or Home's. */
function WideHeader({
  project,
  onboarding,
  onHelp,
}: {
  project: string | undefined;
  onboarding: boolean;
  onHelp: () => void;
}) {
  const { pathname } = useLocation();
  return (
    <header className="flex min-h-24 items-stretch border-b bg-paper-raised">
      {/* The logomark spans both rows: the breadcrumb, search and notifications, then a project's tabs. The header is
        as tall on every page (96 px, `min-h-24`), the tab row left empty where there is no project, so the page
        below never moves; the logomark sits in its square cell with a 4 px margin. It is drawn from its masks in `ink` and
        `sage` (`PencilImage`), so it sits on the header's own paper with no cell of its own. */}
      <div className="relative w-24 shrink-0">
        <Link to="/" className="absolute inset-0 p-1" aria-label="fact home">
          <PencilImage name="logomark" className="size-full" />
        </Link>
      </div>
      <div className="flex min-w-0 flex-1 flex-col px-4 sm:px-6">
        <Header onHelp={onHelp} />
        {project && !onboarding && <ProjectTabs project={project} />}
        {!project && HOME_PATHS.has(pathname) && <HomeTabs />}
      </div>
    </header>
  );
}

/** Every navigation is remembered, so a detail page's Back restores its list as it was (`backTarget`). */
function useRememberLocation() {
  const { pathname, searchStr } = useLocation();
  useEffect(() => {
    rememberLocation(pathname, searchStr);
  }, [pathname, searchStr]);
}

function SignedInShell() {
  const { project } = useParams({ strict: false });
  const viewing = useProjectAccess(project);
  // signed out, the stream names the project's topic alone and nothing notifies
  const { signedIn } = allowed(viewing);
  usePageLiveUpdates(!signedIn);
  useNotifiedDevice(signedIn);
  const ready = useReadyChats(signedIn);
  useSayInView(ready !== undefined); // the API keeps it for a person of fact's alone, who it answers
  useRememberLocation();
  const [help, setHelp] = useState(false);
  const [frame, setFrame] = useState<NarrowFrame | null>(null);
  const narrow = useNarrow();
  // an onboarding project has no tabs: its one page is the onboarding view
  const known = useQuery({ ...projectQuery(project ?? ""), enabled: project !== undefined });
  const onboarding = known.data?.status === "onboarding";
  return (
    <AccessContext value={viewing}>
      <NarrowFrameContext value={setFrame}>
        <div className="flex min-h-screen flex-col max-lg:min-h-dvh">
          {narrow ? (
            <NarrowHeader frame={frame} />
          ) : (
            <WideHeader
              project={project}
              onboarding={onboarding}
              onHelp={() => {
                setHelp(true);
              }}
            />
          )}
          <NewVersionBanner />
          {signedIn && <HaltBanner />}
          {signedIn && <UpgradeBanner />}
          <Outlet />
          {signedIn && <ChatPopup />}
          {ready && <ReadyCards chats={ready} />}
          <Shortcuts project={project} open={help} onOpenChange={setHelp} />
          {!narrow && <VersionLine />}
          {narrow && !onboarding && frame?.bottomBar !== false && <BottomBar project={project} />}
        </div>
      </NarrowFrameContext>
    </AccessContext>
  );
}
