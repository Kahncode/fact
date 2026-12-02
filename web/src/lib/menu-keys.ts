import type { KeyboardEvent } from "react";

/** Arrow keys, Home and End move through a menu's items; Tab closes it (`onTab`). */
export function moveMenuFocus(event: KeyboardEvent<HTMLElement>, onTab?: () => void) {
  const items = [
    ...event.currentTarget.querySelectorAll<HTMLElement>(
      '[role="menuitem"], [role="menuitemradio"], [role="menuitemcheckbox"]',
    ),
  ];
  const at = items.indexOf(document.activeElement as HTMLElement);
  const next: Record<string, number> = {
    ArrowDown: (at + 1) % items.length,
    ArrowUp: (at - 1 + items.length) % items.length,
    Home: 0,
    End: items.length - 1,
  };
  if (event.key === "Tab") onTab?.();
  if (!(event.key in next)) return;
  event.preventDefault();
  items[next[event.key] ?? 0]?.focus();
}
