import { Link } from "@tanstack/react-router";

import { HandCircle } from "@/components/hand-drawn";
import { cn } from "@/lib/utils";

const TABS = [
  { label: "Home", to: "/$project", exact: true },
  { label: "Inbox", to: "/$project/inbox", exact: false },
  { label: "Tasks", to: "/$project/tasks", exact: false },
  { label: "Runs", to: "/$project/runs", exact: false },
  { label: "Insights", to: "/$project/insights", exact: false },
  { label: "Settings", to: "/$project/settings", exact: false },
] as const;

/** A project's tabs, like a GitHub repository's; Settings sits apart on the right. The active one is circled. */
export function ProjectTabs({ project }: { project: string }) {
  return (
    <nav aria-label="Project" className="overflow-x-auto px-4 sm:px-6">
      <ul className="flex min-w-max items-center gap-1 px-1 py-2">
        {TABS.map((tab) => (
          <li key={tab.label} className={cn(tab.label === "Settings" && "ml-auto pl-6")}>
            <Link
              to={tab.to}
              params={{ project }}
              activeOptions={{ exact: tab.exact }}
              className="relative block rounded-md px-3 py-1.5 text-sm text-ink-muted hover:text-ink aria-[current=page]:font-medium aria-[current=page]:text-ink"
            >
              {({ isActive }) => (
                <>
                  {tab.label}
                  {isActive && <HandCircle className="text-sage" />}
                </>
              )}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
