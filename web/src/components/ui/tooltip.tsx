import * as TooltipPrimitive from "@radix-ui/react-tooltip";
import type { ComponentProps, ReactNode } from "react";

import { cn } from "@/lib/utils";

// The one tooltip of the UI (style "paper card"): a raised paper card with a thin border, a soft shadow and a small
// arrow, opening on hover and on keyboard focus. Radix gives it `role="tooltip"`, the trigger's `aria-describedby`,
// Escape to close and a position that stays in view (it flips and shifts at the window's edges). Never use a native
// `title=` to explain something: it does not open on focus and cannot be styled.

const DELAY_MS = 250;

export interface TooltipProps {
  /** What the tooltip says; nothing (empty or undefined) leaves the trigger alone. */
  content: ReactNode;
  /** The trigger: one element that takes a ref and focus (a button, a link, or a span with `tabIndex`). */
  children: ReactNode;
  side?: "top" | "right" | "bottom" | "left";
  align?: "start" | "center" | "end";
  className?: string;
}

export function Tooltip({
  content,
  children,
  side = "top",
  align = "center",
  className,
}: TooltipProps) {
  if (content === undefined || content === null || content === "") return <>{children}</>;
  return (
    // A provider per tooltip: no app-wide wrapper to forget, in the app or in a component test.
    <TooltipPrimitive.Provider delayDuration={DELAY_MS} skipDelayDuration={300}>
      <TooltipPrimitive.Root>
        <TooltipPrimitive.Trigger asChild>{children}</TooltipPrimitive.Trigger>
        <TooltipPrimitive.Portal>
          <TooltipPrimitive.Content
            side={side}
            align={align}
            sideOffset={6}
            collisionPadding={8}
            className={cn(
              "z-50 max-w-72 rounded-[8px] border border-line bg-paper-raised px-3 py-2 text-[13px] leading-normal text-ink shadow-[0_8px_24px_rgba(47,46,43,0.12)]",
              "animate-in fade-in-0 zoom-in-95 data-[state=closed]:animate-out data-[state=closed]:fade-out-0",
              className,
            )}
          >
            {content}
            <TooltipPrimitive.Arrow asChild width={12} height={6}>
              {/* the two slanted sides only, overlapping the card's border so the arrow reads as part of it */}
              <svg viewBox="0 0 12 6" className="-mt-px overflow-visible" aria-hidden="true">
                <path d="M0 0 L6 6 L12 0" className="fill-paper-raised stroke-line" />
              </svg>
            </TooltipPrimitive.Arrow>
          </TooltipPrimitive.Content>
        </TooltipPrimitive.Portal>
      </TooltipPrimitive.Root>
    </TooltipPrimitive.Provider>
  );
}

/**
 * A focusable wrapper for a trigger that cannot take focus or pointer events itself (a disabled button, an icon), so
 * its tooltip still opens on hover and keyboard focus. `label` names it for a screen reader when it holds only an icon.
 */
export function TooltipTarget({
  children,
  label,
  className,
  ...rest
}: ComponentProps<"span"> & { label?: string }) {
  return (
    <span
      {...rest}
      tabIndex={0}
      role={label ? "img" : undefined}
      aria-label={label}
      className={cn(
        "inline-flex rounded-sm focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
        className,
      )}
    >
      {children}
    </span>
  );
}
