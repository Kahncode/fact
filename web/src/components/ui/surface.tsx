import type { ComponentProps } from "react";

import { cn } from "@/lib/utils";

// The surfaces (docs/web/design/DESIGN.md, Components): a card is flat, bordered, on `card`; a popover floats
// (tooltip, menu, dropdown) with `shadow-popover`; a dialog is modal with `shadow-modal`. The classes are here once.

/** The card's frame, for an element that is not a `div` (a list, a link, a form). */
export const CARD = "rounded-md border bg-card text-card-foreground";
/** The floating surface every popover, menu, tooltip and chart tooltip shares. */
export const POPOVER_SURFACE =
  "rounded-md border bg-popover text-popover-foreground shadow-popover";

const PADDING = { default: "px-4 py-3", compact: "p-3", none: "" } as const;

/** A card: flat and bordered; `compact` (12 px) or default (16 by 12 px) padding, or `none` for a list inside. */
export function Surface({
  padding = "default",
  className,
  ...props
}: ComponentProps<"div"> & { padding?: keyof typeof PADDING }) {
  return <div {...props} className={cn(CARD, PADDING[padding], className)} />;
}
