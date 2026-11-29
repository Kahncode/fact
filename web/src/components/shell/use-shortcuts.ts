import { useNavigate } from "@tanstack/react-router";
import { useEffect, useEffectEvent, useRef } from "react";

import { isShortcut } from "@/lib/keys";
import { CHORD_MS, goTarget, type GoKey } from "@/lib/shortcuts";

const GO_KEYS = new Set<string>(["h", "i", "t", "r"]);

/** Move the focus to the next (`step` 1) or previous row link of the page's list; Enter then follows it. */
function moveRow(step: number): boolean {
  const rows = [...document.querySelectorAll<HTMLElement>("[data-row-link]")];
  if (rows.length === 0) return false;
  const at = rows.findIndex((row) => row === document.activeElement);
  const next =
    rows[
      at === -1
        ? step > 0
          ? 0
          : rows.length - 1
        : Math.min(Math.max(at + step, 0), rows.length - 1)
    ];
  next?.focus();
  next?.scrollIntoView({ block: "nearest" });
  return true;
}

/**
 * The shortcuts that work on every page: `g h|i|t|r` navigate, `j`/`k` move through a list's rows (a page with
 * keys of its own, the inbox, handles them first), `?` opens the help.
 */
export function useShortcuts(project: string | undefined, openHelp: () => void) {
  const navigate = useNavigate();
  const pendingGo = useRef(0); // when `g` was pressed; 0: no chord going
  const onKey = useEffectEvent((event: KeyboardEvent) => {
    if (event.defaultPrevented || !isShortcut(event)) return;
    const chord = pendingGo.current > 0 && event.timeStamp - pendingGo.current <= CHORD_MS;
    pendingGo.current = 0;
    if (chord && GO_KEYS.has(event.key)) {
      event.preventDefault();
      void navigate(goTarget(event.key as GoKey, project));
      return;
    }
    if (event.key === "g") {
      pendingGo.current = event.timeStamp || 1;
    } else if (event.key === "?") {
      event.preventDefault();
      openHelp();
    } else if ((event.key === "j" || event.key === "k") && moveRow(event.key === "j" ? 1 : -1)) {
      event.preventDefault();
    }
  });
  useEffect(() => {
    const listener = (event: KeyboardEvent) => {
      onKey(event);
    };
    document.addEventListener("keydown", listener);
    return () => {
      document.removeEventListener("keydown", listener);
    };
  }, []);
}
