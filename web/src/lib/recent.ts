import { useEffect, useSyncExternalStore } from "react";

// The tasks and runs opened last, kept in the browser (localStorage), newest first: what the header's
// search-and-command box lists before any text (docs/spec/11-ui-and-notifications.md, Keyboard and search).

export type Recent =
  | { itemType: "task"; project: string; key: string; title: string }
  | {
      itemType: "run";
      project: string;
      id: string;
      taskKey: string;
      taskTitle?: string | undefined;
    };

const STORAGE_KEY = "fact:recent";
/** How many are kept. */
export const RECENT_MAX = 8;

const listeners = new Set<() => void>();

function same(a: Recent, b: Recent): boolean {
  if (a.itemType === "task" && b.itemType === "task")
    return a.key.toLowerCase() === b.key.toLowerCase();
  return a.itemType === "run" && b.itemType === "run" && a.id === b.id;
}

function isRecent(value: unknown): value is Recent {
  if (typeof value !== "object" || value === null) return false;
  const item = value as Record<string, unknown>;
  if (typeof item.project !== "string") return false;
  if (item.itemType === "task")
    return typeof item.key === "string" && typeof item.title === "string";
  return item.itemType === "run" && typeof item.id === "string" && typeof item.taskKey === "string";
}

function read(): string {
  try {
    return localStorage.getItem(STORAGE_KEY) ?? "[]";
  } catch {
    return "[]"; // storage refused (private mode, quota): nothing recent
  }
}

let cachedText = "";
let cached: readonly Recent[] = [];

/** The recent items, newest first; a stored value that is not a list of them reads as none. */
export function recentItems(): readonly Recent[] {
  const text = read();
  if (text !== cachedText) {
    cachedText = text;
    let parsed: unknown;
    try {
      parsed = JSON.parse(text);
    } catch {
      parsed = [];
    }
    cached = Array.isArray(parsed) ? parsed.filter(isRecent).slice(0, RECENT_MAX) : [];
  }
  return cached;
}

/** Put `item` first, once, keeping the newest `RECENT_MAX`. */
export function remember(item: Recent) {
  const items = [item, ...recentItems().filter((known) => !same(known, item))].slice(0, RECENT_MAX);
  try {
    localStorage.setItem(STORAGE_KEY, JSON.stringify(items));
  } catch {
    return;
  }
  for (const listener of listeners) listener();
}

function subscribe(listener: () => void) {
  listeners.add(listener);
  window.addEventListener("storage", listener);
  return () => {
    listeners.delete(listener);
    window.removeEventListener("storage", listener);
  };
}

/** The recent items, kept current as pages are opened (in this tab or another). */
export function useRecent(): readonly Recent[] {
  return useSyncExternalStore(subscribe, recentItems);
}

/** Remember `item` as opened once it is known, and again when it changes (its title read afresh). */
export function useRemember(item: Recent | undefined) {
  const signature = item ? JSON.stringify(item) : "";
  useEffect(() => {
    if (signature) remember(JSON.parse(signature) as Recent);
  }, [signature]);
}
