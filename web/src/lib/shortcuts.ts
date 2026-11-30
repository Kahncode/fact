// The Linear-style shortcuts (docs/spec/11-ui-and-notifications.md, Pages and URLs), as the `?` help lists them.

export interface Shortcut {
  keys: readonly string[];
  does: string;
}

export const SHORTCUTS: readonly { title: string; shortcuts: readonly Shortcut[] }[] = [
  {
    title: "Anywhere",
    shortcuts: [
      { keys: ["/"], does: "Search or run a command" },
      { keys: ["Ctrl", "K"], does: "Search or run a command (⌘K on a Mac)" },
      { keys: ["g", "h"], does: "Go to Home" },
      { keys: ["g", "i"], does: "Go to the Inbox" },
      { keys: ["g", "t"], does: "Go to Tasks (Projects outside a project)" },
      { keys: ["g", "r"], does: "Go to Runs" },
      { keys: ["?"], does: "Show these shortcuts" },
    ],
  },
  {
    title: "Lists",
    shortcuts: [
      { keys: ["j"], does: "Next row" },
      { keys: ["k"], does: "Previous row" },
      { keys: ["Enter"], does: "Open the row" },
    ],
  },
  {
    title: "Inbox",
    shortcuts: [
      { keys: ["a"], does: "Approve" },
      { keys: ["x"], does: "Reject" },
    ],
  },
];

/** How long after `g` its second key still counts. */
export const CHORD_MS = 1500;

export type GoKey = "h" | "i" | "t" | "r";

/** Where `g <key>` goes: the project's tab inside a project, the page across projects outside one. */
export function goTarget(key: GoKey, project: string | undefined) {
  if (project) {
    const tabs = {
      h: "/$project",
      i: "/$project/inbox",
      t: "/$project/tasks",
      r: "/$project/runs",
    } as const;
    return { to: tabs[key], params: { project } };
  }
  // Home holds the inbox across projects; there are no tasks across projects, so `g t` picks a project.
  const pages = { h: "/", i: "/", t: "/projects", r: "/runs" } as const;
  return { to: pages[key] };
}

/** The window event that opens the shortcuts help, as `?` does (`Shortcuts` listens for it). */
export const OPEN_HELP = "fact:shortcuts-help";

/** Open the shortcuts help from anywhere: the user menu's Keyboard shortcuts. */
export function openShortcutsHelp() {
  window.dispatchEvent(new Event(OPEN_HELP));
}
