// Where the project switcher sends you: the page you are on in the project picked, or its closest parent when it
// cannot exist there, with the filters that mean the same in every project (docs/spec/ui.md, Switching project). What
// only the opened page can tell (whether the project has the workflow or the scorer carried over) is that page's
// fallback (`useSwitched`, `@/lib/switched`).

import { chatsSearch } from "@/lib/chats-search";
import { NEW_CHAT } from "@/lib/chats";
import { parseInsightsSearch, RANGES } from "@/lib/insights";
import { parseRunsSearch } from "@/lib/runs-search";
import { parseScorerSearch } from "@/lib/scorer-search";
import { parseTasksSearch } from "@/lib/tasks-search";

/** The open page: its path, and its search as the router parsed it from the address. */
export interface Place {
  pathname: string;
  search: Record<string, unknown>;
}

/** The pages of the project picked that a switch opens. */
type ProjectRoute =
  | "/projects/$project"
  | `/projects/$project/${"inbox" | "chats" | "chats/$key" | "tasks" | "runs" | "insights" | "settings"}`
  | `/projects/$project/improve/${"benchmarks" | "comparisons" | "experiments" | "scorers" | "scorers/$name"}`;

export interface ProjectTarget {
  to: ProjectRoute;
  /** The route's parameters other than the project. */
  params: { key?: string; name?: string };
  search: object;
}

function target(to: ProjectRoute, search: object = {}, params: ProjectTarget["params"] = {}) {
  return { to, params, search };
}

/** The Chats filter alone: not what was searched, nor the chat Home has open. */
function chatFilter(search: Record<string, unknown>) {
  const { filter } = chatsSearch(search);
  return filter ? { filter } : {};
}

function tasksTarget(search: Record<string, unknown>) {
  const kept = parseTasksSearch(search);
  delete kept.text;
  delete kept.label;
  return target("/projects/$project/tasks", kept);
}

function runsTarget(search: Record<string, unknown>) {
  const kept = parseRunsSearch(search);
  delete kept.version;
  delete kept.page;
  return target("/projects/$project/runs", kept);
}

function insightsTarget(search: Record<string, unknown>) {
  const { workflow, stage } = parseInsightsSearch(search);
  // as the address has it, the default range too
  const range = RANGES.find((known) => known === search.range);
  return target("/projects/$project/insights", {
    ...(range && { range }),
    ...(workflow && { workflow }),
    ...(stage && { stage }),
  });
}

/** An Improve view stays; what is opened in one gives its list, but a scorer, which is known by its name. */
function improveTarget(
  view: string | undefined,
  name: string | undefined,
  search: Record<string, unknown>,
) {
  if (view === "scorers") {
    if (name === undefined) return target("/projects/$project/improve/scorers");
    return target("/projects/$project/improve/scorers/$name", parseScorerSearch(search), { name });
  }
  if (view === "comparisons" || view === "new-comparison") {
    return target("/projects/$project/improve/comparisons");
  }
  if (view === "experiments") return target("/projects/$project/improve/experiments");
  return target("/projects/$project/improve/benchmarks");
}

/** The page of a project (`parts`: its path after the project's name) in another one. */
function pageTarget(parts: string[], search: Record<string, unknown>): ProjectTarget {
  const [tab, first, second] = parts;
  switch (tab) {
    case "inbox":
      return target("/projects/$project/inbox");
    case "chats":
      return first === NEW_CHAT
        ? target("/projects/$project/chats/$key", chatFilter(search), { key: NEW_CHAT })
        : target("/projects/$project/chats", chatFilter(search));
    case "tasks":
      return tasksTarget(first === undefined ? search : {});
    case "runs":
      return runsTarget(first === undefined ? search : {});
    case "insights":
      return insightsTarget(search);
    case "improve":
      return improveTarget(first, second, search);
    case "settings":
      return target("/projects/$project/settings");
    default:
      return target("/projects/$project");
  }
}

function segments(pathname: string): string[] {
  return pathname.split("/").filter(Boolean).map(decodeURIComponent);
}

/** Where picking a project goes from `place`, a page of `current` (none outside a project). */
export function projectTarget(
  { pathname, search }: Place,
  current: string | undefined,
): ProjectTarget {
  const [root, project, ...parts] = segments(pathname);
  if (current !== undefined && root === "projects" && project === current) {
    return pageTarget(parts, search);
  }
  if (root === "inbox") return target("/projects/$project/inbox");
  if (root === "chats") return target("/projects/$project/chats", chatFilter(search));
  return target("/projects/$project");
}

/** Where picking Home goes: a project's Inbox or Chats open Home's, any other page its Overview. */
export function homeTarget({ pathname, search }: Place, current: string | undefined) {
  const [root, project, tab] = segments(pathname);
  const inProject = current !== undefined && root === "projects" && project === current;
  if (inProject && tab === "inbox") return { to: "/inbox" as const, search: {} };
  if (inProject && tab === "chats") return { to: "/chats" as const, search: chatFilter(search) };
  return { to: "/" as const, search: {} };
}
