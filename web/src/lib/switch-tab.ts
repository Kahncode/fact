// Where the project switcher sends you in another project: the same tab (docs/spec/11-ui-and-notifications.md, Pages
// and URLs).

const TABS = {
  inbox: "/$project/inbox",
  tasks: "/$project/tasks",
  runs: "/$project/runs",
  insights: "/$project/insights",
  settings: "/$project/settings",
} as const;

/** The tab of `current` the path is on (a task or a run counts as its list's tab), so a switch keeps it. */
export function tabRoute(pathname: string, current: string | undefined) {
  const [first, tab] = pathname.split("/").filter(Boolean).map(decodeURIComponent);
  if (current === undefined || first !== current || tab === undefined) return "/$project";
  return Object.hasOwn(TABS, tab) ? TABS[tab as keyof typeof TABS] : "/$project";
}
