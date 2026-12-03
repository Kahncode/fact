import type { Schemas } from "@/api/client";
import type { Allowed } from "@/lib/access";
import type { PageAction } from "@/lib/page-actions";
import type { Recent } from "@/lib/recent";
import { syncItem } from "@/lib/command-sync";
import { API_STATE_STATUS, STATUS_LABELS } from "@/lib/task-states";

// What the header's search-and-command box lists (docs/spec/11-ui-and-notifications.md, Keyboard and search): the
// recent tasks and runs, the open page's actions, the pages to go to (project tabs and views, settings), and the
// projects, tasks and runs `GET /api/v1/search` found.

export type Target =
  | { to: "/" | "/projects" }
  | {
      to:
        | "/projects/$project"
        | "/projects/$project/inbox"
        | "/projects/$project/runs"
        | "/projects/$project/insights"
        | "/projects/$project/settings";
      params: { project: string };
    }
  | {
      to: "/projects/$project/tasks";
      params: { project: string };
      search?: { view?: "all" | "finished" | undefined };
    }
  | { to: "/projects/$project/tasks/$key"; params: { project: string; key: string } }
  | { to: "/projects/$project/runs/$runId"; params: { project: string; runId: string } };

export type Command =
  { commandType: "go"; target: Target } | { commandType: "do"; run: () => void };

export type CommandGroup = "Recent" | "Actions" | "Pages" | "Projects" | "Tasks" | "Runs";

export interface CommandItem {
  id: string;
  group: CommandGroup;
  label: string;
  detail?: string | undefined;
  /** The project it belongs to. */
  project?: string | undefined;
  /** Its sort when the group does not say it (a recent item), and its state: `task`, `closed`, `running` ... */
  meta?: string | undefined;
  /** Shown muted, as a closed task. */
  done?: boolean;
  command: Command;
}

export interface CommandContext {
  /** The project whose page is open. */
  project: string | undefined;
  /** Every project, for their tabs outside a project, with what the viewer may open in each (`@/lib/access`). */
  projects: readonly { name: string; allowed: PageRights }[];
  recent: readonly Recent[];
  actions: readonly PageAction[];
  found: Schemas["SearchResults"] | undefined;
  /** The project an issue's repository belongs to, if any: where a key not mirrored yet is synced. */
  projectOfRepo?: ((repo: string) => string | undefined) | undefined;
  /** Sync an issue from its tracker now: the box's one action on what it found (it only reads the tracker). */
  sync?: ((project: string, key: string) => void) | undefined;
  /**
   * What the viewer may do on the open project (`@/lib/access`; all outside a project): without `write`, no action at
   * all (not even Sync from GitHub, which writes the mirror); a page only with what it `needs` (the Inbox, Settings).
   */
  allowed?: PageRights | undefined;
}

/** What the box asks of `Allowed`: whether to offer actions, and the pages a project's tabs need. */
export type PageRights = Pick<Allowed, "write" | "inbox" | "admin">;

const EVERY_RIGHT: PageRights = { write: true, inbox: true, admin: true };

/** A project's pages: its tabs, the Tasks tab's views and its settings, with the words that find them. */
const PROJECT_PAGES: readonly {
  label: string;
  words: string;
  target: (project: string) => Target;
  /** What the viewer must be allowed to go there: the Inbox, Settings. */
  needs?: "inbox" | "admin";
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
    needs: "inbox",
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
    label: "Settings",
    words: "config workflows repositories pause",
    target: (project) => ({ to: "/projects/$project/settings", params: { project } }),
    needs: "admin",
  },
];

const GLOBAL_PAGES: readonly { label: string; detail?: string; target: Target }[] = [
  { label: "Home", detail: "every project", target: { to: "/" } },
  { label: "Projects", target: { to: "/projects" } },
];

/** Every word of `text` is in the fields, in any order. */
function matches(text: string, ...fields: (string | undefined)[]): boolean {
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
function pages(text: string, context: CommandContext): CommandItem[] {
  const global = GLOBAL_PAGES.filter(
    ({ label, detail }) =>
      (!context.project || label !== "Home") && (!text || matches(text, label, detail)),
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

function recentItems(recent: readonly Recent[]): CommandItem[] {
  return recent.map((item): CommandItem => {
    if (item.itemType === "task") {
      return {
        id: `recent:task:${item.key}`,
        group: "Recent",
        label: item.key,
        detail: item.title,
        project: item.project,
        meta: "task",
        command: {
          commandType: "go",
          target: {
            to: "/projects/$project/tasks/$key",
            params: { project: item.project, key: item.key },
          },
        },
      };
    }
    return {
      id: `recent:run:${item.id}`,
      group: "Recent",
      label: item.id,
      detail: `${item.taskKey}${item.taskTitle ? ` · ${item.taskTitle}` : ""}`,
      project: item.project,
      meta: "run",
      command: {
        commandType: "go",
        target: {
          to: "/projects/$project/runs/$runId",
          params: { project: item.project, runId: item.id },
        },
      },
    };
  });
}

function actionItems(text: string, actions: readonly PageAction[]): CommandItem[] {
  return actions
    .filter((action) => !text || matches(text, action.label, action.detail))
    .map((action) => ({
      id: `action:${action.id}`,
      group: "Actions",
      label: action.label,
      detail: action.detail,
      command: { commandType: "do", run: action.run },
    }));
}

function foundItems(found: Schemas["SearchResults"]): CommandItem[] {
  const projects: CommandItem[] = found.projects.map(({ name }) => ({
    id: `project:${name}`,
    group: "Projects",
    label: name,
    command: { commandType: "go", target: { to: "/projects/$project", params: { project: name } } },
  }));
  const tasks: CommandItem[] = found.tasks.map((task) => ({
    id: `task:${task.key}`,
    group: "Tasks",
    label: task.key,
    detail: task.title,
    project: task.project,
    meta: STATUS_LABELS[API_STATE_STATUS[task.state]],
    done: task.state === "closed",
    command: {
      commandType: "go",
      target: {
        to: "/projects/$project/tasks/$key",
        params: { project: task.project, key: task.key },
      },
    },
  }));
  const runs: CommandItem[] = found.runs.map((run) => ({
    id: `run:${run.id}`,
    group: "Runs",
    label: run.id,
    detail: `${run.task_key}${run.task_title ? ` · ${run.task_title}` : ""}`,
    project: run.project,
    meta: run.outcome ?? run.status,
    command: {
      commandType: "go",
      target: {
        to: "/projects/$project/runs/$runId",
        params: { project: run.project, runId: run.id },
      },
    },
  }));
  return [...projects, ...tasks, ...runs];
}

/**
 * The box's items for `text`, in the order listed. Without text: the recent tasks and runs, then the open page's
 * actions, then the pages to go to. With text: the page's actions (and Sync from GitHub when the text names an issue)
 * and the pages that match, then the projects, tasks and runs found. Nothing here starts, stops or answers anything
 * (`page-actions.ts`): a sync only reads the tracker.
 */
export function commandItems(text: string, context: CommandContext): CommandItem[] {
  const query = text.trim();
  if (context.allowed?.write === false) {
    return query
      ? [...pages(query, context), ...(context.found ? foundItems(context.found) : [])]
      : [...recentItems(context.recent), ...pages("", context)];
  }
  if (!query) {
    return [
      ...recentItems(context.recent),
      ...actionItems("", context.actions),
      ...pages("", context),
    ];
  }
  return [
    ...syncItem(query, context),
    ...actionItems(query, context.actions),
    ...pages(query, context),
    ...(context.found ? foundItems(context.found) : []),
  ];
}
