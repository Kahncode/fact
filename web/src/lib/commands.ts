import type { Schemas } from "@/api/client";
import type { Allowed } from "@/lib/access";
import type { PageAction } from "@/lib/page-actions";
import type { Recent } from "@/lib/recent";
import { matches, pages } from "@/lib/command-pages";
import { syncItem } from "@/lib/command-sync";
import { API_STATE_STATUS, STATUS_LABELS } from "@/lib/task-states";

// What the header's search-and-command box lists (docs/spec/ui.md, Keyboard and search): the
// recent tasks and runs, the open page's actions, the pages to go to (project tabs and views, settings), and the
// projects, tasks and runs `GET /api/v1/search` found.

export type Target =
  | { to: "/" | "/inbox" | "/projects" }
  | {
      to:
        | "/projects/$project"
        | "/projects/$project/inbox"
        | "/projects/$project/chats"
        | "/projects/$project/runs"
        | "/projects/$project/insights"
        | "/projects/$project/improve/benchmarks"
        | "/projects/$project/improve/comparisons"
        | "/projects/$project/improve/experiments"
        | "/projects/$project/improve/scorers"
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
   * all (not even Sync from GitHub, which writes the mirror); a page only with what it `needs` (Settings).
   */
  allowed?: PageRights | undefined;
}

/** What the box asks of `Allowed`: whether to offer actions, and the pages a project's tabs need. */
export type PageRights = Pick<Allowed, "write" | "admin">;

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
