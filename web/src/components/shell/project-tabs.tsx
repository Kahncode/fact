import { Link } from "@tanstack/react-router";

import { HandCircle } from "@/components/hand-drawn";
import { Icon } from "@/components/icons";
import { useReadOnly } from "@/lib/access";
import type { IconName } from "@/lib/icons";
import { cn } from "@/lib/utils";

/** The tabs; `public` the ones a viewer who only reads the project has (its Inbox and Settings are not public). */
const TABS: readonly {
  label: string;
  to: string;
  exact: boolean;
  icon: IconName;
  public: boolean;
}[] = [
  { label: "Home", to: "/projects/$project", exact: true, icon: "home", public: true },
  { label: "Inbox", to: "/projects/$project/inbox", exact: false, icon: "inbox", public: false },
  { label: "Tasks", to: "/projects/$project/tasks", exact: false, icon: "tasks", public: true },
  { label: "Runs", to: "/projects/$project/runs", exact: false, icon: "runs", public: true },
  {
    label: "Insights",
    to: "/projects/$project/insights",
    exact: false,
    icon: "insights",
    public: true,
  },
  {
    label: "Settings",
    to: "/projects/$project/settings",
    exact: false,
    icon: "settings",
    public: false,
  },
];

/** A project's tabs, like a GitHub repository's; Settings sits apart on the right. The active one is circled. */
export function ProjectTabs({ project }: { project: string }) {
  const readOnly = useReadOnly();
  const tabs = readOnly ? TABS.filter((tab) => tab.public) : TABS;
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
