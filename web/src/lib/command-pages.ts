import type { CommandContext, CommandItem, PageRights, Target } from "@/lib/commands";

const EVERY_RIGHT: PageRights = { write: true, admin: true };

/** A project's pages: its tabs, the Tasks tab's and the Improve tab's views and its settings, with the words that find
 *  them. Every one but Settings is every reader's (`@/lib/access`). */
const PROJECT_PAGES: readonly {
  label: string;
  words: string;
  target: (project: string) => Target;
  /** What the viewer must be allowed to go there: Settings. */
  needs?: "admin";
}[] = [
  {
    label: "Home",
    words: "",
    target: (project) => ({ to: "/projects/$project", params: { project } }),
  },
  {
    label: "Inbox",
    words: "notifications",
    target: (project) => ({ to: "/projects/$project/inbox", params: { project } }),
  },
  {
    label: "Chats",
    words: "planning sessions",
    target: (project) => ({ to: "/projects/$project/chats", params: { project } }),
  },
  {
    label: "Tasks",
    words: "queue",
    target: (project) => ({ to: "/projects/$project/tasks", params: { project } }),
  },
  {
    label: "All tasks",
    words: "closed search",
    target: (project) => ({
      to: "/projects/$project/tasks",
      params: { project },
      search: { view: "all" },
    }),
  },
  {
    label: "Finished tasks",
    words: "done closed",
    target: (project) => ({
      to: "/projects/$project/tasks",
      params: { project },
      search: { view: "finished" },
    }),
  },
  {
    label: "Runs",
    words: "",
    target: (project) => ({ to: "/projects/$project/runs", params: { project } }),
  },
  {
    label: "Insights",
    words: "cost usage tokens",
    target: (project) => ({ to: "/projects/$project/insights", params: { project } }),
  },
  {
    label: "Benchmarks",
    words: "improve points",
    target: (project) => ({ to: "/projects/$project/improve/benchmarks", params: { project } }),
  },
  {
    label: "Comparisons",
    words: "improve variants benchmarks",
    target: (project) => ({ to: "/projects/$project/improve/comparisons", params: { project } }),
  },
  {
    label: "Experiments",
    words: "improve variants",
    target: (project) => ({ to: "/projects/$project/improve/experiments", params: { project } }),
  },
  {
    label: "Scorers",
    words: "improve scores",
    target: (project) => ({ to: "/projects/$project/improve/scorers", params: { project } }),
  },
  {
    label: "Settings",
    words: "config workflows repositories pause",
    target: (project) => ({ to: "/projects/$project/settings", params: { project } }),
    needs: "admin",
  },
];

const GLOBAL_PAGES: readonly { label: string; detail?: string; target: Target }[] = [
  { label: "Home", detail: "every project", target: { to: "/" } },
  { label: "Inbox", detail: "every project", target: { to: "/inbox" } },
  { label: "Projects", target: { to: "/projects" } },
];

/** Inside a project, Home and Inbox are its own pages. */
const PROJECT_LABELS = new Set(PROJECT_PAGES.map(({ label }) => label));

/** Every word of `text` is in the fields, in any order. */
export function matches(text: string, ...fields: (string | undefined)[]): boolean {
  const haystack = fields.join("\n").toLowerCase();
  return text
    .toLowerCase()
    .split(/\s+/)
    .every((word) => haystack.includes(word));
}

/** A project's pages matching `text` (all for none); the open project's by their words, another's by its name too. */
function projectPages(
  text: string,
  project: string,
  current: boolean,
  allowed: PageRights,
): CommandItem[] {
  return PROJECT_PAGES.filter(
    ({ label, words, needs }) =>
      (needs === undefined || allowed[needs]) &&
      (!text || matches(text, label, words, current ? undefined : project)),
  ).map(({ label, target }) => ({
    id: `go:${project}:${label}`,
    group: "Pages",
    label: `Go to ${label}`,
    project,
    command: { commandType: "go", target: target(project) },
  }));
}

/**
 * The pages to go to: the open project's pages; outside a project, every project's once there is text; then the pages
 * across projects.
 */
export function pages(text: string, context: CommandContext): CommandItem[] {
  const global = GLOBAL_PAGES.filter(
    ({ label, detail }) =>
      (!context.project || !PROJECT_LABELS.has(label)) && (!text || matches(text, label, detail)),
  ).map(({ label, detail, target }): CommandItem => ({
    id: `go:${target.to}`,
    group: "Pages",
    label: `Go to ${label}`,
    detail,
    command: { commandType: "go", target },
  }));
  const current = context.project
    ? projectPages(text, context.project, true, context.allowed ?? EVERY_RIGHT)
    : [];
  const others =
    text && !context.project
      ? context.projects.flatMap(({ name, allowed }) => projectPages(text, name, false, allowed))
      : [];
  return [...current, ...others, ...global];
}
