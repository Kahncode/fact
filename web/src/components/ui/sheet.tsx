import { useRouter, type RouterHistory } from "@tanstack/react-router";
import { useEffect, useRef, type ComponentProps, type ReactNode, type RefObject } from "react";
import { createPortal } from "react-dom";

import { Icon } from "@/components/icons";
import type { IconName } from "@/lib/icons";
import { cn } from "@/lib/utils";

// The bottom sheet (docs/design/components.md, Components: Sheet): on a narrow window (docs/design/patterns.md, The
// narrow layout) a menu opens in it, from the bottom edge, in place of a `Popover`. It is modal, on the modal layer (z
// 50) over the dialog's backdrop: Escape, a tap outside and Back's gesture (the router's history blocks that one
// navigation and closes the sheet instead) close it. The focus moves into it on opening, stays inside while it is
// open, and goes back to what had it on closing. Its rows (`SheetItem`) are 44 px, for a thumb.

const FOCUSABLE =
  'a[href], button:not([disabled]), input:not([disabled]), textarea:not([disabled]), select:not([disabled]), [tabindex]:not([tabindex="-1"]), [role^="menuitem"]';

function focusables(panel: HTMLElement): HTMLElement[] {
  return [...panel.querySelectorAll<HTMLElement>(FOCUSABLE)];
}

/** Tab and Shift+Tab go round the sheet's own controls, never out of it. */
function keepFocus(event: React.KeyboardEvent, panel: HTMLElement | null) {
  if (event.key !== "Tab" || !panel?.contains(event.target as Node)) return;
  const all = focusables(panel);
  const first = all[0];
  const last = all.at(-1);
  if (!first || !last) return;
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
}

/** Back's gesture closes the open sheet: the router's history blocks that navigation once. */
function useBackCloses(open: boolean, close: RefObject<() => void>) {
  // outside a router (a component test of the sheet alone) there is no history to block
  const history = (useRouter({ warn: false }) as { history: RouterHistory } | undefined)?.history;
  useEffect(() => {
    if (!open || !history) return undefined;
    return history.block({
      blockerFn: ({ action }: { action: string }) => {
        if (action !== "BACK") return false;
        close.current();
        return true;
      },
      enableBeforeUnload: false,
    });
  }, [open, history, close]);
}

/** Escape closes it; the focus goes in on opening and back to what had it on closing. */
function useModalFocus(
  open: boolean,
  panel: RefObject<HTMLDivElement | null>,
  close: RefObject<() => void>,
) {
  useEffect(() => {
    if (!open) return undefined;
    const before = document.activeElement as HTMLElement | null;
    const current = panel.current;
    const start =
      current?.querySelector<HTMLElement>("[data-autofocus], [aria-current]") ??
      (current ? focusables(current)[0] : undefined);
    (start ?? current)?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        close.current();
      }
    };
    document.addEventListener("keydown", onKey);
    return () => {
      document.removeEventListener("keydown", onKey);
      // an action picked in it may have moved the focus on (a dialog it opened, a form's field): that stays
      const now = document.activeElement;
      if (now === null || now === document.body || current?.contains(now)) before?.focus();
    };
  }, [open, panel, close]);
}

export function Sheet({
  open,
  onClose,
  label,
  keepMounted = false,
  className,
  children,
}: {
  open: boolean;
  /** Escape, a tap outside, Back, or a pick that closes it. */
  onClose: () => void;
  /** The dialog's accessible name ("Go to", "More", "Account"). */
  label: string;
  /**
   * Its content stays mounted while closed, hidden: an action whose state outlives the pick (a confirmation it
   * opens) keeps it.
   */
  keepMounted?: boolean;
  className?: string;
  children: ReactNode;
}) {
  const panel = useRef<HTMLDivElement>(null);
  const close = useRef(onClose);
  useEffect(() => {
    close.current = onClose;
  });
  useBackCloses(open, close);
  useModalFocus(open, panel, close);
  if (!open && !keepMounted) return null;
  return createPortal(
    <SheetSurface panel={panel} open={open} label={label} onClose={onClose} className={className}>
      {children}
    </SheetSurface>,
    document.body,
  );
}

/** The backdrop and the panel on it, at the bottom edge. */
function SheetSurface({
  panel,
  open,
  label,
  onClose,
  className,
  children,
}: {
  panel: RefObject<HTMLDivElement | null>;
  open: boolean;
  label: string;
  onClose: () => void;
  className: string | undefined;
  children: ReactNode;
}) {
  return (
    <div
      hidden={!open}
      className="fixed inset-0 z-50 flex flex-col justify-end bg-ink/30"
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
    >
      <div
        ref={panel}
        role="dialog"
        aria-modal="true"
        aria-label={label}
        tabIndex={-1}
        onKeyDown={(event) => {
          keepFocus(event, panel.current);
        }}
        className={cn(
          // a menu's rows (the switcher's, the account's) are a thumb's height here too
          "flex max-h-[85vh] w-full flex-col gap-0.5 overflow-y-auto rounded-t-md border-t bg-popover p-2 pb-[calc(1rem+env(safe-area-inset-bottom))] text-popover-foreground shadow-modal outline-none [&_[role^=menuitem]]:min-h-11 [&_[role^=menuitem]]:px-3",
          className,
        )}
      >
        {children}
      </div>
    </div>
  );
}

const ROW =
  "flex min-h-11 w-full items-center gap-3 rounded-md px-3 text-left text-sm text-ink outline-none transition-colors hover:bg-accent focus-visible:bg-accent aria-[current]:bg-sage-soft aria-[current]:font-medium disabled:pointer-events-none disabled:opacity-50";

/**
 * One row of a sheet: its icon, its label, a count or a control at its right. `current` is the page or view it
 * names; `danger` the destructive one, last and after a `SheetSeparator`. A row that is a link takes `SHEET_ROW`.
 */
export function SheetItem({
  icon,
  count,
  current = false,
  danger = false,
  className,
  children,
  ...props
}: ComponentProps<"button"> & {
  icon?: IconName | undefined;
  count?: ReactNode;
  current?: boolean;
  danger?: boolean;
}) {
  return (
    <button
      type="button"
      aria-current={current ? "page" : undefined}
      {...props}
      className={cn(ROW, danger && "text-status-failed", className)}
    >
      {icon && <Icon name={icon} className={danger ? undefined : "text-ink-muted"} />}
      <span className="min-w-0 flex-1 truncate">{children}</span>
      {count}
    </button>
  );
}

/** A sheet row's classes, for a row that is a link (`<Link className={SHEET_ROW}>`). */
export const SHEET_ROW = ROW;

/** A group's title in a sheet ("Go to", "Show", "Sort by"). */
export function SheetTitle({ children }: { children: ReactNode }) {
  return <h2 className="px-3 pt-3 pb-1 text-xs font-medium text-ink-muted">{children}</h2>;
}

/** The rule between groups, and before the destructive row. */
export function SheetSeparator() {
  return <div role="separator" className="-mx-2 my-1 h-px bg-border" />;
}
