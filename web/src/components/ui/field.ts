import { cva } from "class-variance-authority";
import { createContext } from "react";

// The one field recipe (docs/web/design/DESIGN.md, Components: Input, Textarea): filled with `field` (the sunken
// paper) so it reads as an inset well on the page, a card, a dialog or a side panel; hover darkens the border, focus
// lifts the fill to the card with the ring. `Input`, `Textarea` and `Select` share it.

export const fieldVariants = cva(
  "w-full min-w-0 rounded-md border border-input bg-field text-foreground transition-colors placeholder:text-ink-muted hover:border-ink-muted/50 focus-visible:border-ring focus-visible:bg-card focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none disabled:cursor-default disabled:opacity-60 aria-invalid:border-status-failed/60",
  {
    variants: {
      size: {
        default: "h-9 px-3 text-sm",
        sm: "h-8 px-2.5 text-sm",
        /** A textarea: its height is its rows. */
        area: "px-3 py-2 text-sm",
      },
      mono: { true: "font-mono", false: "" },
    },
    defaultVariants: { size: "default", mono: false },
  },
);

/** What the field around an `Input` or `Textarea` says of its value: `invalid` marks it (`aria-invalid`). */
export const FieldState = createContext<{ invalid: boolean }>({ invalid: false });
