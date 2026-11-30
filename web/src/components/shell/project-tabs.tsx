import { Link } from "@tanstack/react-router";

import { HandCircle } from "@/components/hand-drawn";
import { Icon } from "@/components/icons";
import type { IconName } from "@/lib/icons";
import { cn } from "@/lib/utils";

const TABS: readonly { label: string; to: string; exact: boolean; icon: IconName }[] = [
  { label: "Home", to: "/$project", exact: true, icon: "home" },
  { label: "Inbox", to: "/$project/inbox", exact: false, icon: "inbox" },
  { label: "Tasks", to: "/$project/tasks", exact: false, icon: "tasks" },
  { label: "Runs", to: "/$project/runs", exact: false, icon: "runs" },
  { label: "Insights", to: "/$project/insights", exact: false, icon: "insights" },
  { label: "Settings", to: "/$project/settings", exact: false, icon: "settings" },
];

/** A project's tabs, like a GitHub repository's; Settings sits apart on the right. The active one is circled. */
export function ProjectTabs({ project }: { project: string }) {
  return (
    <nav aria-label="Project" className="-ml-3 overflow-x-auto">
      <ul className="flex min-w-max items-center gap-1 px-1 pt-1 pb-2">
        {TABS.map((tab) => (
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
