import { Link } from "@tanstack/react-router";

import { HandCircle } from "@/components/hand-drawn";
import { Icon } from "@/components/icons";
import { useAllowed, type Allowed } from "@/lib/access";
import type { IconName } from "@/lib/icons";
import { cn } from "@/lib/utils";

/** The tabs; `needs` what the viewer must be allowed to see one (`@/lib/access`): the Inbox, Settings. */
const TABS: readonly {
  label: string;
  to: string;
  exact: boolean;
  icon: IconName;
  needs?: keyof Pick<Allowed, "inbox" | "admin">;
}[] = [
  { label: "Home", to: "/projects/$project", exact: true, icon: "home" },
  { label: "Inbox", to: "/projects/$project/inbox", exact: false, icon: "inbox", needs: "inbox" },
  { label: "Tasks", to: "/projects/$project/tasks", exact: false, icon: "tasks" },
  { label: "Runs", to: "/projects/$project/runs", exact: false, icon: "runs" },
  {
    label: "Insights",
    to: "/projects/$project/insights",
    exact: false,
    icon: "insights",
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
    // The padding leaves room for the active tab's loop (it overhangs the link by 6 px, plus its stroke), which would
    // otherwise overflow this scroll container and show scrollbars; the negative margins keep the tabs where they were.
    <nav aria-label="Project" className="-mt-1 -mr-2 -ml-5 overflow-x-auto">
      <ul className="flex min-w-max items-center gap-1 px-3 pt-2 pb-2">
        {tabs.map((tab) => (
          <li key={tab.label} className={cn(tab.label === "Settings" && "ml-auto pl-6")}>
            <Link
              to={tab.to}
              params={{ project }}
              activeOptions={{ exact: tab.exact }}
              className="group relative flex items-center gap-1.5 rounded-md px-3 py-1.5 text-sm text-ink-muted hover:text-ink aria-[current=page]:font-medium aria-[current=page]:text-ink"
            >
              {({ isActive }) => (
                <>
                  <Icon name={tab.icon} className={isActive ? "text-sage-ink" : undefined} />
                  {tab.label}
                  {isActive && <HandCircle seed={tab.label} className="text-sage" />}
                </>
              )}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
