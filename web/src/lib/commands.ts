import type { Schemas } from "@/api/client";

// What the header's search box lists (docs/spec/11-ui-and-notifications.md, Pages and URLs): the actions (go to a page,
// start a run for a task) and the projects, tasks and runs `GET /api/v1/search` found.

export type Target =
  | { to: "/" | "/projects" | "/runs" }
  | {
      to:
        | "/$project"
        | "/$project/inbox"
        | "/$project/tasks"
        | "/$project/runs"
        | "/$project/insights"
        | "/$project/settings";
      params: { project: string };
    }
  | { to: "/$project/tasks/$key"; params: { project: string; key: string } }
  | { to: "/$project/runs/$runId"; params: { project: string; runId: string } };

export type Command =
  { kind: "go"; target: Target } | { kind: "start"; project: string; taskKey: string };

export type CommandGroup = "Actions" | "Projects" | "Tasks" | "Runs";

export interface CommandItem {
  id: string;
  group: CommandGroup;
  label: string;
  detail?: string | undefined;
  command: Command;
}

const PROJECT_TABS = [
  ["Home", "/$project"],
  ["Inbox", "/$project/inbox"],
  ["Tasks", "/$project/tasks"],
  ["Runs", "/$project/runs"],
  ["Insights", "/$project/insights"],
  ["Settings", "/$project/settings"],
] as const;

/** The pages to go to: the current project's tabs, then the pages across projects. */
function pages(project: string | undefined): CommandItem[] {
  const tabs: CommandItem[] = project
    ? PROJECT_TABS.map(([tab, to]) => ({
        id: `go:${to}`,
        group: "Actions",
        label: `Go to ${tab}`,
        detail: project,
        command: { kind: "go", target: { to, params: { project } } },
      }))
    : [];
  const global: CommandItem[] = [
    {
      id: "go:/",
      group: "Actions",
      label: "Go to Home",
      detail: "every project",
      command: { kind: "go", target: { to: "/" } },
    },
    {
      id: "go:/projects",
      group: "Actions",
      label: "Go to Projects",
      command: { kind: "go", target: { to: "/projects" } },
    },
    {
      id: "go:/runs",
      group: "Actions",
      label: "Go to all runs",
      command: { kind: "go", target: { to: "/runs" } },
    },
  ];
  return [...tabs, ...(project ? global.slice(1) : global)];
}

function matches(item: CommandItem, text: string): boolean {
  return `${item.label}\n${item.detail ?? ""}`.toLowerCase().includes(text.toLowerCase());
}

/**
 * The box's items for `text`, in the order listed: the pages to go to, then projects, tasks and runs, and last the
 * actions that start a run, so that Enter on a task's key opens the task and starting a run is always a deliberate choice.
 */
export function commandItems(
  text: string,
  project: string | undefined,
  found: Schemas["SearchResults"] | undefined,
): CommandItem[] {
  const query = text.trim();
  const actions = pages(project).filter((item) => !query || matches(item, query));
  if (!query || !found) return actions;
  const starts: CommandItem[] = found.tasks
    .filter((task) => task.can_start)
    .map((task) => ({
      id: `start:${task.key}`,
      group: "Actions",
      label: `Start a run for ${task.key}`,
      detail: task.title,
      command: { kind: "start", project: task.project, taskKey: task.key },
    }));
  const projects: CommandItem[] = found.projects.map(({ name }) => ({
    id: `project:${name}`,
    group: "Projects",
    label: name,
    command: { kind: "go", target: { to: "/$project", params: { project: name } } },
  }));
  const tasks: CommandItem[] = found.tasks.map((task) => ({
    id: `task:${task.key}`,
    group: "Tasks",
    label: task.key,
    detail: task.title,
    command: {
      kind: "go",
      target: { to: "/$project/tasks/$key", params: { project: task.project, key: task.key } },
    },
  }));
  const runs: CommandItem[] = found.runs.map((run) => ({
    id: `run:${run.id}`,
    group: "Runs",
    label: run.id,
    detail: `${run.task_key}${run.task_title ? ` · ${run.task_title}` : ""} · ${run.outcome ?? run.status}`,
    command: {
      kind: "go",
      target: { to: "/$project/runs/$runId", params: { project: run.project, runId: run.id } },
    },
  }));
  return [...actions, ...projects, ...tasks, ...runs, ...starts];
}
