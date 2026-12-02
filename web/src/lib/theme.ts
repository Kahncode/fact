import { useSyncExternalStore } from "react";

// The app's theme (docs/web/design/DESIGN.md, Dark theme): `data-theme` on <html>, light or dark. The user menu's
// choice is Light, Dark or System; Light and Dark are saved in localStorage, System saves nothing and follows the
// system's setting, live. web/index.html's inline script applies the same rule before first paint, so the page never
// flashes the other theme (keep its storage key in step with `STORAGE_KEY`).

export type ThemeChoice = "light" | "dark" | "system";

const STORAGE_KEY = "fact-theme";
const CHANGED = "fact:theme";
const DARK_QUERY = "(prefers-color-scheme: dark)";

function systemDark(): boolean {
  return typeof window.matchMedia === "function" && window.matchMedia(DARK_QUERY).matches;
}

/** The saved choice, System when none is saved (or storage is unavailable). */
export function themeChoice(): ThemeChoice {
  let saved: string | null;
  try {
    saved = localStorage.getItem(STORAGE_KEY);
  } catch {
    saved = null;
  }
  return saved === "light" || saved === "dark" ? saved : "system";
}

/** Put the theme a choice means on <html>. */
export function applyTheme(choice: ThemeChoice = themeChoice()) {
  const dark = choice === "dark" || (choice === "system" && systemDark());
  document.documentElement.setAttribute("data-theme", dark ? "dark" : "light");
}

/** Save a choice (System forgets the saved one) and apply it at once. */
export function setThemeChoice(choice: ThemeChoice) {
  try {
    if (choice === "system") localStorage.removeItem(STORAGE_KEY);
    else localStorage.setItem(STORAGE_KEY, choice);
  } catch {
    // storage refused (private mode): the choice holds for this page only
  }
  applyTheme(choice);
  window.dispatchEvent(new Event(CHANGED));
}

/** Follow the system's setting while the choice is System. Returns the unsubscribe. */
export function followSystemTheme(): () => void {
  if (typeof window.matchMedia !== "function") return () => undefined;
  const query = window.matchMedia(DARK_QUERY);
  const onChange = () => {
    if (themeChoice() === "system") applyTheme("system");
  };
  query.addEventListener("change", onChange);
  return () => {
    query.removeEventListener("change", onChange);
  };
}

function subscribe(onChange: () => void): () => void {
  window.addEventListener(CHANGED, onChange);
  window.addEventListener("storage", onChange);
  return () => {
    window.removeEventListener(CHANGED, onChange);
    window.removeEventListener("storage", onChange);
  };
}

/** The current choice, re-rendering when it changes (here or in another tab). */
export function useThemeChoice(): ThemeChoice {
  return useSyncExternalStore(subscribe, themeChoice, () => "system");
}
