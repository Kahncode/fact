import { Link, useMatchRoute } from "@tanstack/react-router";
import { useState, type Dispatch, type ReactNode, type SetStateAction } from "react";

import { Icon } from "@/components/icons";
import { useProjectSummaries } from "@/components/projects/summary";
import {
  BAR_TABS,
  useHomeCounts,
  useHomeTabs,
  useProjectTabs,
  useYourTurnCount,
  type Tab,
} from "@/components/shell/tabs";
import { CountBadge } from "@/components/ui/count-badge";
import { SHEET_ROW, Sheet } from "@/components/ui/sheet";
import { useAllowed } from "@/lib/access";

// The narrow layout's bottom bar (docs/design/patterns.md, The narrow layout): the tabs under the thumb. In a project
// Home, Inbox, Chats and Tasks, then More, whose sheet holds the others the viewer may see (Runs, Insights, Improve,
// Settings for an admin); on Home its own tabs (`HOME_TABS`). Inbox and Chats keep their counts. It sticks to the
// window's bottom at the end of the frame, so it takes its own room and never covers the end of a page, and pads the
// phone's bottom safe area.

const ITEM =
  "flex h-15 min-w-0 flex-1 flex-col items-center justify-center gap-0.5 text-xs text-ink-muted outline-none focus-visible:bg-accent aria-[current=page]:font-semibold aria-[current=page]:text-sage-ink";

/** A tab's icon, with its count over its corner. */
function ItemIcon({ tab, count }: { tab: Pick<Tab, "icon">; count?: number | undefined }) {
  return (
    <span className="relative grid h-6 place-items-center px-3">
      <Icon name={tab.icon} className="size-5" />
      {count !== undefined && count > 0 && (
        <CountBadge value={count} className="absolute -top-2 left-1/2 ml-1" />
      )}
    </span>
  );
}

function BarLink({
  tab,
  project,
  count,
}: {
  tab: Pick<Tab, "label" | "to" | "exact" | "icon">;
  project?: string;
  count?: number | undefined;
}) {
  return (
    <Link
      to={tab.to}
      params={project === undefined ? {} : { project }}
      activeOptions={{ exact: tab.exact }}
      className={ITEM}
    >
      <ItemIcon tab={tab} count={count} />
      {tab.label}
    </Link>
  );
}

/** Whether More's sheet is open, and its setter. */
type MoreOpen = [boolean, Dispatch<SetStateAction<boolean>>];

/**
 * More: the project's other tabs, in a sheet; current while one of them is open. Its open state is `BottomBar`'s: the
 * bar a signed-out visitor sees turns into a signed-in person's once the session is known, and a sheet opened before
 * that stays open.
 */
function More({
  project,
  tabs,
  state,
}: {
  project: string;
  tabs: readonly Tab[];
  state: MoreOpen;
}) {
  const [open, setOpen] = state;
  const matchRoute = useMatchRoute();
  const current = tabs.some((tab) =>
    matchRoute({ to: tab.to, params: { project }, fuzzy: !tab.exact }),
  );
  const close = () => {
    setOpen(false);
  };
  return (
    <>
      <button
        type="button"
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-current={current ? "page" : undefined}
        className={ITEM}
        onClick={() => {
          setOpen(true);
        }}
      >
        <ItemIcon tab={{ icon: "menu" }} />
        More
      </button>
      <Sheet open={open} onClose={close} label="More">
        {tabs.map((tab) => (
          <Link
            key={tab.label}
            to={tab.to}
            params={{ project }}
            activeOptions={{ exact: tab.exact }}
            onClick={close}
            className={SHEET_ROW}
          >
            <Icon name={tab.icon} className="text-ink-muted" />
            {tab.label}
          </Link>
        ))}
      </Sheet>
    </>
  );
}

function Bar({ label, children }: { label: string; children: ReactNode }) {
  return (
    <nav
      aria-label={label}
      className="sticky bottom-0 z-20 mt-auto flex border-t bg-paper-raised pb-[env(safe-area-inset-bottom)]"
    >
      {children}
    </nav>
  );
}

/** How many of the project's tasks need you: the switcher's count, the Inbox's. */
function useNeedsYou(project: string): number {
  const { summaries } = useProjectSummaries();
  return summaries.find((summary) => summary.project.name === project)?.needsYou ?? 0;
}

function ProjectBar({ project, more }: { project: string; more: MoreOpen }) {
  const tabs = useProjectTabs();
  const yourTurn = useYourTurnCount(project);
  const needsYou = useNeedsYou(project);
  const counts: Record<string, number> = { Inbox: needsYou, Chats: yourTurn };
  return (
    <Bar label="Project">
      {tabs
        .filter((tab) => BAR_TABS.has(tab.label))
        .map((tab) => (
          <BarLink key={tab.label} tab={tab} project={project} count={counts[tab.label]} />
        ))}
      <More project={project} tabs={tabs.filter((tab) => !BAR_TABS.has(tab.label))} state={more} />
    </Bar>
  );
}

/** A signed-out visitor of a public project reads no project summaries: no Inbox count. */
function PublicProjectBar({ project, more }: { project: string; more: MoreOpen }) {
  const tabs = useProjectTabs();
  return (
    <Bar label="Project">
      {tabs
        .filter((tab) => BAR_TABS.has(tab.label))
        .map((tab) => (
          <BarLink key={tab.label} tab={tab} project={project} />
        ))}
      <More project={project} tabs={tabs.filter((tab) => !BAR_TABS.has(tab.label))} state={more} />
    </Bar>
  );
}

function HomeBar() {
  const tabs = useHomeTabs();
  const counts = useHomeCounts();
  if (tabs.length < 2) return null;
  return (
    <Bar label="Home">
      {tabs.map((tab) => (
        <BarLink key={tab.label} tab={tab} count={tab.counts && counts[tab.counts]} />
      ))}
    </Bar>
  );
}

/** The bottom bar of the page: a project's tabs inside one, Home's elsewhere. */
export function BottomBar({ project }: { project: string | undefined }) {
  const { signedIn } = useAllowed();
  const more = useState(false);
  if (project === undefined) return signedIn ? <HomeBar /> : null;
  return signedIn ? (
    <ProjectBar project={project} more={more} />
  ) : (
    <PublicProjectBar project={project} more={more} />
  );
}
