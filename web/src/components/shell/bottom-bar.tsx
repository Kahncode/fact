import { Link, useMatchRoute } from "@tanstack/react-router";
import { useState, type ReactNode } from "react";

import { Icon } from "@/components/icons";
import {
  BAR_TABS,
  useHomeCounts,
  useHomeTabs,
  useNeedsYouCount,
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

/** A tab's icon, with its count's badge over its corner. */
function ItemIcon({ tab, badge }: { tab: Pick<Tab, "icon">; badge?: ReactNode }) {
  return (
    <span className="relative grid h-6 place-items-center px-3">
      <Icon name={tab.icon} className="size-5" />
      {badge}
    </span>
  );
}

function Badge({ value }: { value: number }) {
  return value > 0 && <CountBadge value={value} className="absolute -top-2 left-1/2 ml-1" />;
}

function NeedsYouBadge({ project }: { project: string }) {
  return <Badge value={useNeedsYouCount(project)} />;
}

function YourTurnBadge({ project }: { project: string }) {
  return <Badge value={useYourTurnCount(project)} />;
}

function BarLink({
  tab,
  project,
  badge,
}: {
  tab: Pick<Tab, "label" | "to" | "exact" | "icon">;
  project?: string;
  badge?: ReactNode;
}) {
  return (
    <Link
      to={tab.to}
      params={project === undefined ? {} : { project }}
      activeOptions={{ exact: tab.exact }}
      className={ITEM}
    >
      <ItemIcon tab={tab} badge={badge} />
      {tab.label}
    </Link>
  );
}

/** More: the project's other tabs, in a sheet; current while one of them is open. */
function More({ project, tabs }: { project: string; tabs: readonly Tab[] }) {
  const [open, setOpen] = useState(false);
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

/**
 * A signed-out visitor of a public project reads no project summaries: no Inbox or Chats count. It is the one bar
 * before and after the session is known, so its links stay the same elements and a tap in progress on one lands.
 */
function ProjectBar({ project }: { project: string }) {
  const tabs = useProjectTabs();
  const { signedIn } = useAllowed();
  const badges: Record<string, ReactNode> = signedIn
    ? {
        Inbox: <NeedsYouBadge project={project} />,
        Chats: <YourTurnBadge project={project} />,
      }
    : {};
  return (
    <Bar label="Project">
      {tabs
        .filter((tab) => BAR_TABS.has(tab.label))
        .map((tab) => (
          <BarLink key={tab.label} tab={tab} project={project} badge={badges[tab.label]} />
        ))}
      <More project={project} tabs={tabs.filter((tab) => !BAR_TABS.has(tab.label))} />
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
        <BarLink
          key={tab.label}
          tab={tab}
          badge={tab.counts && <Badge value={counts[tab.counts]} />}
        />
      ))}
    </Bar>
  );
}

/** The bottom bar of the page: a project's tabs inside one, Home's elsewhere. */
export function BottomBar({ project }: { project: string | undefined }) {
  const { signedIn } = useAllowed();
  if (project === undefined) return signedIn ? <HomeBar /> : null;
  return <ProjectBar project={project} />;
}
