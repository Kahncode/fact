import { useQuery } from "@tanstack/react-query";

import { yourTurnCountQuery } from "@/api/chat-queries";
import {
  needsYouCountsQuery,
  problemsToFixQuery,
  projectsQuery,
  unresolvedCountQuery,
} from "@/api/queries";
import { useAllowed, type Allowed } from "@/lib/access";
import type { IconName } from "@/lib/icons";

// The tabs of a project and of Home (docs/spec/ui.md, Navigation), one list each: the header's tab row reads them from
// `lg`, the narrow layout's bottom bar and its More below.

/** The tabs; `needs` what the viewer must be allowed to see one (`@/lib/access`): Settings, admin. Every other tab is
 *  every reader's, a public project's visitor included, its calls to action off for a `read` viewer. */
export interface Tab {
  label: string;
  to: string;
  exact: boolean;
  icon: IconName;
  needs?: keyof Pick<Allowed, "admin">;
}

export const PROJECT_TABS: readonly Tab[] = [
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

/** Home's tab, and whether it is a signed-in person's alone (a public view has no chat). */
export interface HomeTab extends Pick<Tab, "label" | "to" | "exact" | "icon"> {
  signedIn: boolean;
  /** What its badge counts: what is open in the inbox, or the chats waiting on you (Your turn). */
  counts?: "inbox" | "chats";
}

/** Home's tabs, the header's row and the narrow layout's bottom bar alike. */
export const HOME_TABS: readonly HomeTab[] = [
  { label: "Overview", to: "/", exact: true, icon: "home", signedIn: false },
  { label: "Inbox", to: "/inbox", exact: false, icon: "inbox", signedIn: true, counts: "inbox" },
  { label: "Chats", to: "/chats", exact: false, icon: "ai", signedIn: true, counts: "chats" },
];

/**
 * Home's tabs the viewer sees, or none: before there is a project of your own there are none, nor while that is not
 * known, so they never flash.
 */
export function useHomeTabs(): readonly HomeTab[] {
  const { signedIn } = useAllowed();
  const projects = useQuery(projectsQuery);
  if (projects.isPending || projects.data?.length === 0) return [];
  return HOME_TABS.filter((tab) => signedIn || !tab.signedIn);
}

/**
 * How many chats wait on the person (Your turn), as the bottom bar and the tabs count it; `undefined` for Home's. The
 * API counts them: a page that shows no chat never loads their list.
 */
export function useYourTurnCount(project: string | undefined): number {
  return useQuery(yourTurnCountQuery(project)).data ?? 0;
}

/**
 * How many tasks need the person in `project` (every project's when undefined): the switcher's count, and a project's
 * Inbox tab at every width.
 */
export function useNeedsYouCount(project: string | undefined): number {
  const counts = useQuery(needsYouCountsQuery).data ?? {};
  if (project !== undefined) return counts[project] ?? 0;
  return Object.values(counts).reduce((sum, count) => sum + count, 0);
}

/**
 * What is open in Home's Inbox: every project's items, and one for each project with a problem to fix. Its tab and the
 * header's inbox icon count the same.
 */
export function useInboxCount(): number {
  const items = useQuery(unresolvedCountQuery).data ?? 0;
  return items + (useQuery(problemsToFixQuery).data?.length ?? 0);
}

/** The count of each of Home's tabs that has one. */
export function useHomeCounts(): Record<NonNullable<HomeTab["counts"]>, number> {
  return { inbox: useInboxCount(), chats: useYourTurnCount(undefined) };
}

/** A project's tabs the viewer sees. */
export function useProjectTabs(): readonly Tab[] {
  const allowed = useAllowed();
  return PROJECT_TABS.filter((tab) => tab.needs === undefined || allowed[tab.needs]);
}

/** The project tabs the narrow layout's bottom bar holds; the others are under its More. */
export const BAR_TABS: ReadonlySet<string> = new Set(["Home", "Inbox", "Chats", "Tasks"]);

/** The pages outside a project that are no tab of Home's, by their path's first level. */
const OTHER_PAGES: Record<string, string> = {
  projects: "Projects",
  account: "API tokens",
  admin: "Admin",
  new: "New project",
};

/** The open page's name under the narrow header's switcher: its tab's, or the page's outside a project. */
export function pageName(pathname: string): string | undefined {
  const [root, , tab] = pathname.split("/").filter(Boolean);
  if (root === "projects" && pathname.split("/").filter(Boolean).length >= 2) {
    const found = PROJECT_TABS.find((each) => each.to.split("/")[3] === tab);
    return found?.label ?? "Home";
  }
  const home = HOME_TABS.find((each) => each.to === pathname);
  if (home) return home.label;
  return root === undefined ? undefined : OTHER_PAGES[root];
}
