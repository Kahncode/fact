import type { RefObject } from "react";

import { useShortcuts } from "@/lib/shortcuts";

// `j`/`k` and Enter in a list whose rows lead somewhere (docs/spec/11-ui-and-notifications.md, Keyboard and search).
// A row leads where its link marked `data-row-link` leads (`DataTable`'s `linked`): the keys move the focus between
// those links, which shows the row as focused, and Enter follows the focused one.

/** How a row whose link has the keyboard focus (`j`/`k`) shows it: shaded, with a sage bar at its left. */
export const FOCUSED_ROW =
  "has-[[data-row-link]:focus-visible]:bg-paper-sunken/50 has-[[data-row-link]:focus-visible]:shadow-[inset_3px_0_0_var(--color-sage)]";

function rowLinks(list: HTMLElement | null): HTMLElement[] {
  return list ? [...list.querySelectorAll<HTMLElement>("[data-row-link]")] : [];
}

function move(list: HTMLElement | null, step: number): boolean {
  const rows = rowLinks(list);
  if (rows.length === 0) return false;
  const at = rows.findIndex((row) => row === document.activeElement);
  const next =
    at === -1
      ? rows[step > 0 ? 0 : rows.length - 1]
      : rows[Math.min(Math.max(at + step, 0), rows.length - 1)];
  next?.focus();
  next?.scrollIntoView({ block: "nearest" });
  return true;
}

/** Registers `j`, `k` and Enter under `scope` (the page's name) for the rows of `list`, while `enabled`. */
export function useRowKeys(scope: string, list: RefObject<HTMLElement | null>, enabled = true) {
  useShortcuts(
    scope,
    [
      { keys: ["j"], label: "Next row", run: () => move(list.current, 1) },
      { keys: ["k"], label: "Previous row", run: () => move(list.current, -1) },
      {
        keys: ["Enter"],
        label: "Open the row",
        run: () => {
          const focused = rowLinks(list.current).find((row) => row === document.activeElement);
          if (!focused) return false;
          focused.click();
        },
      },
    ],
    enabled,
  );
}
