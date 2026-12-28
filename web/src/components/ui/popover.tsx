import { useRef, type ReactNode } from "react";

import { POPOVER_SURFACE } from "@/components/ui/surface";
import { useDismiss } from "@/lib/use-dismiss";
import { cn } from "@/lib/utils";

// The one popover (docs/design/components.md, Components: Popover, Menu, Dialog): the floating surface under its
// trigger (or above it, `side="top"`), on the dropdown layer (z 30). Escape and a click outside close it; Escape gives the focus back to the
// trigger. A menu, a switcher, a multi-select and a small form all open in it.

export function Popover({
  open,
  onClose,
  trigger,
  align = "start",
  side = "bottom",
  keepMounted = false,
  className,
  rootClassName,
  children,
}: {
  open: boolean;
  /** Escape (`refocus`: give the focus back to the trigger) or a click outside. */
  onClose: (refocus: boolean) => void;
  /** What opens it: a button with `aria-expanded`. */
  trigger: ReactNode;
  /** Which edge of the trigger it lines up with. */
  align?: "start" | "end";
  /** Where it opens: under the trigger, or above it (a control docked at the bottom, as the composer's model picker). */
  side?: "bottom" | "top";
  /** Its content stays mounted while closed, hidden: an action's state outlives the pick (as `Sheet`'s). */
  keepMounted?: boolean;
  /** The surface's own classes: its width, padding, layout, role-specific styles. */
  className?: string;
  /** The wrapper's classes (the trigger and the surface sit in it). */
  rootClassName?: string;
  /** The surface's content; render the role (`menu`, `dialog`, a `form`) on an element inside, or pass it here. */
  children: ReactNode;
}) {
  const root = useRef<HTMLDivElement>(null);
  useDismiss(root, open, (refocus) => {
    onClose(refocus);
    if (refocus) root.current?.querySelector<HTMLElement>("[aria-expanded]")?.focus();
  });
  return (
    <div ref={root} className={cn("relative", rootClassName)}>
      {trigger}
      {(open || keepMounted) && (
        <div
          data-popover={open ? "" : undefined}
          hidden={!open}
          className={cn(
            POPOVER_SURFACE,
            "absolute z-30 max-w-[calc(100vw-2rem)] text-sm",
            side === "top" ? "bottom-full mb-1" : "top-full mt-1",
            align === "end" ? "right-0" : "left-0",
            className,
          )}
        >
          {children}
        </div>
      )}
    </div>
  );
}
