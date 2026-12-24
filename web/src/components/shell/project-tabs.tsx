import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";

import { HandCircle } from "@/components/hand-drawn";
import { Icon } from "@/components/icons";
import { CountBadge } from "@/components/ui/count-badge";
import {
  useNeedsYouCount,
  useProjectTabs,
  useYourTurnCount,
  type Tab,
} from "@/components/shell/tabs";
import { useAllowed } from "@/lib/access";
import { cn } from "@/lib/utils";

/**
 * A project's tabs, like a GitHub repository's; Settings sits apart on the right. The active one is circled. Inbox and
 * Chats carry their counts, for a signed-in person alone.
 */
export function ProjectTabs({ project }: { project: string }) {
  const tabs = useProjectTabs();
  const { signedIn } = useAllowed();
  return (
    <TabRow label="Project">
      {tabs.map((tab) => (
        <li key={tab.label} className={cn(tab.label === "Settings" && "ml-auto pl-6")}>
          <TabLink tab={tab} params={{ project }}>
            {signedIn && tab.label === "Inbox" && <NeedsYouCount project={project} />}
            {signedIn && tab.label === "Chats" && <YourTurnCount project={project} />}
          </TabLink>
        </li>
      ))}
    </TabRow>
  );
}

/** The header's second row of tabs, named `label` (a project's, or Home's). */
export function TabRow({ label, children }: { label: string; children: ReactNode }) {
  return (
    // The padding leaves room for the active tab's loop (it overhangs the link by 6 px, plus its stroke), which would
    // otherwise overflow this scroll container and show scrollbars; the negative margins keep the tabs where they were.
    // The bottom one takes in the header's border, so the header stays at its 96 px (`min-h-24`) with tabs too.
    <nav aria-label={label} className="-mt-1 -mr-2 -mb-px -ml-5 overflow-x-auto">
      <ul className="flex min-w-max items-center gap-1 px-3 pt-2 pb-2">{children}</ul>
    </nav>
  );
}

/** One tab: its icon and label, then `children` (a count); circled while its page is open. */
export function TabLink({
  tab,
  params = {},
  children,
}: {
  tab: Pick<Tab, "label" | "to" | "exact" | "icon">;
  params?: { project?: string };
  children?: ReactNode;
}) {
  return (
    <Link
      to={tab.to}
      params={params}
      activeOptions={{ exact: tab.exact }}
      className="group relative flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm text-ink-muted hover:text-ink aria-[current=page]:font-medium aria-[current=page]:text-ink"
    >
      {({ isActive }) => (
        <>
          <Icon name={tab.icon} className={isActive ? "text-sage-ink" : undefined} />
          {tab.label}
          {children}
          {isActive && <HandCircle seed={tab.label} className="text-sage" />}
        </>
      )}
    </Link>
  );
}

/** A tab's count of what waits on the person, in a badge beside its label ("3 your turn"); nothing at none. */
export function TabCount({ value, what }: { value: number; what: string }) {
  if (value === 0) return null;
  return (
    // as tall as the label's line, the 24 px badge overhanging it, so a count never makes the header taller
    <span aria-label={`${String(value)} ${what}`} className="flex h-5 items-center">
      <CountBadge value={value} />
    </span>
  );
}

/** How many of the project's tasks need the person. */
function NeedsYouCount({ project }: { project: string }) {
  return <TabCount value={useNeedsYouCount(project)} what="need you" />;
}

/** How many of the project's chats wait on the person (Your turn). */
function YourTurnCount({ project }: { project: string }) {
  return <TabCount value={useYourTurnCount(project)} what="your turn" />;
}
