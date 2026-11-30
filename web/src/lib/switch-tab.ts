// Where the project switcher sends you in another project: the same tab (docs/spec/11-ui-and-notifications.md, Pages
// and URLs).

const TABS = {
  inbox: "/projects/$project/inbox",
  tasks: "/projects/$project/tasks",
  runs: "/projects/$project/runs",
  insights: "/projects/$project/insights",
  settings: "/projects/$project/settings",
} as const;

/** The tab of `current` the path is on (a task or a run counts as its list's tab), so a switch keeps it. */
export function tabRoute(pathname: string, current: string | undefined) {
  const [root, first, tab] = pathname.split("/").filter(Boolean).map(decodeURIComponent);
  if (current === undefined || root !== "projects" || first !== current || tab === undefined) {
    return "/projects/$project";
  }
  return Object.hasOwn(TABS, tab) ? TABS[tab as keyof typeof TABS] : "/projects/$project";
}
