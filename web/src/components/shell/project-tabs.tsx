import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";

import { chatsQuery } from "@/api/chat-queries";
import { isYourTurn } from "@/components/chats/model";

import { HandCircle } from "@/components/hand-drawn";
import { Icon } from "@/components/icons";
import { useAllowed, type Allowed } from "@/lib/access";
import type { IconName } from "@/lib/icons";
import { cn } from "@/lib/utils";

/** The tabs; `needs` what the viewer must be allowed to see one (`@/lib/access`): Settings, admin. Every other tab is
 *  every reader's, a public project's visitor included, its calls to action off for a `read` viewer. */
interface Tab {
  label: string;
  to: string;
  exact: boolean;
  icon: IconName;
  needs?: keyof Pick<Allowed, "admin">;
}

const TABS: readonly Tab[] = [
  { label: "Home", to: "/projects/$project", exact: true, icon: "home" },
  { label: "Inbox", to: "/projects/$project/inbox", exact: false, icon: "inbox" },
  { label: "Chats", to: "/projects/$project/chats", exact: false, icon: "ai" },
  { label: "Tasks", to: "/projects/$project/tasks", exact: false, icon: "tasks" },
  { label: "Runs", to: "/projects/$project/runs", exact: false, icon: "runs" },
  {
    label: "Insights",
    to: "/projects/$project/insights",
    exact: false,
    icon: "insights",
  },
  {
    label: "Improve",
    to: "/projects/$project/improve",
    exact: false,
    icon: "improve",
  },
  {
    label: "Settings",
    to: "/projects/$project/settings",
    exact: false,
    icon: "settings",
    needs: "admin",
  },
];

/** A project's tabs, like a GitHub repository's; Settings sits apart on the right. The active one is circled. */
export function ProjectTabs({ project }: { project: string }) {
  const allowed = useAllowed();
  const tabs = TABS.filter((tab) => tab.needs === undefined || allowed[tab.needs]);
  return (
    <TabRow label="Project">
      {tabs.map((tab) => (
        <li key={tab.label} className={cn(tab.label === "Settings" && "ml-auto pl-6")}>
          <TabLink tab={tab} params={{ project }}>
            {tab.label === "Chats" && <YourTurnCount project={project} />}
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
    <nav aria-label={label} className="-mt-1 -mr-2 -ml-5 overflow-x-auto">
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

/** How many chats wait on the person (Your turn), beside the Chats tab's label; nothing at none. */
export function YourTurnCount({ project }: { project: string | undefined }) {
  const chats = useQuery(chatsQuery(project));
  const count = (chats.data ?? []).filter(isYourTurn).length;
  if (count === 0) return null;
  return (
    <span
      aria-label={`${String(count)} your turn`}
      className="rounded-full bg-sage-soft px-1.5 font-mono text-xs font-bold text-sage-ink"
    >
      {count}
    </span>
  );
}
