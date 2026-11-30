import { useEffect, useRef, useSyncExternalStore } from "react";

import { isTyping } from "@/lib/keys";

// The one registry of keyboard shortcuts (docs/spec/11-ui-and-notifications.md, Keyboard and search). Every shortcut
// is declared here through `useShortcuts`, by the component that owns it, while it is mounted; a single listener on the
// document dispatches key presses to them, and the `?` sheet lists what is registered, so the handlers and the sheet
// never drift. Kept small, as in Linear: no remapping, and no sequences but `g` then a key.

/** The scope of the shortcuts that work on every page; any other scope is the name of the page (or list) they belong to. */
export const EVERYWHERE = "Everywhere";

/** How long after `g` its second key still counts. */
export const CHORD_MS = 1500;

export interface Shortcut {
  /**
   * The keys, as `KeyboardEvent.key` reads them: one key (`j`, `Enter`, `?`), two for a `g` sequence (`["g", "t"]`),
   * or `Mod+<key>` for Ctrl (⌘ on a Mac) with a key.
   */
  keys: readonly string[];
  /** What it does, as the `?` sheet shows it. */
  label: string;
  /** Runs it; `false` says it did not act, so the key keeps its default and another shortcut may take it. */
  run: (event: KeyboardEvent) => boolean | undefined | void; // eslint-disable-line @typescript-eslint/no-invalid-void-type -- a handler that returns nothing acted
}

export interface Registered extends Shortcut {
  scope: string;
}

let registered: readonly Registered[] = [];
const listeners = new Set<() => void>();
let pendingSince = 0; // when `g` (or another sequence's first key) was pressed; 0: none pending
let pendingKey = "";

function changed() {
  for (const listener of listeners) listener();
}

function isMod(key: string) {
  return key.startsWith("Mod+");
}

function matches(key: string, event: KeyboardEvent): boolean {
  if (isMod(key)) {
    return (
      (event.ctrlKey || event.metaKey) && event.key.toLowerCase() === key.slice(4).toLowerCase()
    );
  }
  return !event.ctrlKey && !event.metaKey && !event.altKey && event.key === key;
}

/** The shortcuts a key press runs, the page's before the ones of every page, the latest registered first. */
function candidates(event: KeyboardEvent, sequence: string | undefined): Registered[] {
  const found = registered.filter((shortcut) =>
    sequence === undefined
      ? shortcut.keys.length === 1 && matches(shortcut.keys[0] ?? "", event)
      : shortcut.keys.length === 2 &&
        shortcut.keys[0] === sequence &&
        matches(shortcut.keys[1] ?? "", event),
  );
  found.reverse();
  return [
    ...found.filter((shortcut) => shortcut.scope !== EVERYWHERE),
    ...found.filter((shortcut) => shortcut.scope === EVERYWHERE),
  ];
}

function runFirst(shortcuts: readonly Registered[], event: KeyboardEvent): boolean {
  for (const shortcut of shortcuts) {
    if (shortcut.run(event) !== false) {
      event.preventDefault();
      return true;
    }
  }
  return false;
}

function onKeyDown(event: KeyboardEvent) {
  if (event.defaultPrevented) return;
  // While a modal dialog (the `?` sheet) is open, its own keys are the only ones, even when a click on its text has
  // left the focus on the page's body.
  if (document.querySelector("[aria-modal=true]")) return;
  const modifier = event.ctrlKey || event.metaKey || event.altKey;
  // Plain keys are typing in a field; a Ctrl/⌘ combination is never text, so it works there too.
  if (!modifier && isTyping(event.target)) return;

  const sequence =
    pendingSince > 0 && event.timeStamp - pendingSince <= CHORD_MS ? pendingKey : undefined;
  pendingSince = 0;
  if (sequence !== undefined && runFirst(candidates(event, sequence), event)) return;
  if (runFirst(candidates(event, undefined), event)) return;
  if (
    !modifier &&
    registered.some((shortcut) => shortcut.keys.length === 2 && shortcut.keys[0] === event.key)
  ) {
    pendingKey = event.key;
    pendingSince = event.timeStamp || 1;
  }
}

/** Adds shortcuts to the registry; the function it returns takes them out. */
export function register(shortcuts: readonly Registered[]): () => void {
  if (registered.length === 0) document.addEventListener("keydown", onKeyDown);
  registered = [...registered, ...shortcuts];
  changed();
  return () => {
    registered = registered.filter((shortcut) => !shortcuts.includes(shortcut));
    if (registered.length === 0) {
      document.removeEventListener("keydown", onKeyDown);
      pendingSince = 0;
    }
    changed();
  };
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** Every registered shortcut, as the `?` sheet lists them; it changes as pages mount and unmount. */
export function useRegisteredShortcuts(): readonly Registered[] {
  return useSyncExternalStore(subscribe, () => registered);
}

/**
 * Registers `shortcuts` under `scope` (`EVERYWHERE` or the page's name) while the component is mounted and `enabled`.
 * Handlers always see the latest render; the registry changes only when a key or a label does.
 */
export function useShortcuts(scope: string, shortcuts: readonly Shortcut[], enabled = true) {
  const latest = useRef(shortcuts);
  useEffect(() => {
    latest.current = shortcuts;
  });
  const signature = shortcuts
    .map((shortcut) => `${shortcut.keys.join(" ")}\t${shortcut.label}`)
    .join("\n");
  useEffect(() => {
    if (!enabled) return;
    return register(
      latest.current.map((shortcut, index) => ({
        scope,
        keys: shortcut.keys,
        label: shortcut.label,
        run: (event: KeyboardEvent) => latest.current[index]?.run(event),
      })),
    );
  }, [scope, signature, enabled]);
}

const MAC = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform);

/** How the sheet shows a shortcut's keys: `Mod+k` reads `⌘ K` on a Mac and `Ctrl K` elsewhere. */
export function keyCaps(keys: readonly string[]): string[] {
  return keys.flatMap((key) =>
    isMod(key) ? [MAC ? "⌘" : "Ctrl", key.slice(4).toUpperCase()] : [key],
  );
}

/** The registered shortcuts by scope, Everywhere first, each key listed once per scope. */
export function sheetSections(
  shortcuts: readonly Registered[],
): { title: string; shortcuts: Registered[] }[] {
  const sections = new Map<string, Registered[]>([[EVERYWHERE, []]]);
  for (const shortcut of shortcuts) {
    const section = sections.get(shortcut.scope) ?? [];
    sections.set(shortcut.scope, section);
    const keys = shortcut.keys.join(" ");
    if (!section.some((known) => known.keys.join(" ") === keys)) section.push(shortcut);
  }
  return [...sections]
    .filter(([, list]) => list.length > 0)
    .map(([title, list]) => ({ title, shortcuts: list }));
}

export type GoKey = "h" | "t" | "r" | "n" | "s";

/**
 * Where `g <key>` goes: `g h` is always Home (`/`, your inbox across projects); the others go to the project's page
 * inside a project, and outside one to the page across projects (there are no tasks across projects, so `g t` lists the
 * projects; there are no Insights nor Settings across projects, so `g n` and `g s` are a project's only and lead Home
 * outside one).
 */
export function goTarget(key: GoKey, project: string | undefined) {
  if (key === "h") return { to: "/" } as const;
  if (project) {
    const tabs = {
      t: "/projects/$project/tasks",
      r: "/projects/$project/runs",
      n: "/projects/$project/insights",
      s: "/projects/$project/settings",
    } as const;
    return { to: tabs[key], params: { project } };
  }
  const pages = { t: "/projects", r: "/runs", n: "/", s: "/" } as const;
  return { to: pages[key] };
}

/** The window event that opens the shortcuts help, as `?` does (`Shortcuts` listens for it). */
export const OPEN_HELP = "fact:shortcuts-help";

/** The window event that opens the project switcher, as `g p` does (`ProjectSwitcher` listens for it). */
export const OPEN_SWITCHER = "fact:project-switcher";

/** Open the project switcher from anywhere. */
export function openProjectSwitcher() {
  window.dispatchEvent(new Event(OPEN_SWITCHER));
}

/** Open the shortcuts help from anywhere: the user menu's Keyboard shortcuts. */
export function openShortcutsHelp() {
  window.dispatchEvent(new Event(OPEN_HELP));
}
