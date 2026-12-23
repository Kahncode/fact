import { Slot } from "@radix-ui/react-slot";
import { cva, type VariantProps } from "class-variance-authority";
import { LoaderCircle } from "lucide-react";
import { useContext } from "react";
import type * as React from "react";

import { ReadOnlyHint } from "@/components/read-only";
import { SHEET_ROW } from "@/components/ui/sheet";
import { useReadOnly } from "@/lib/access";
import { SheetRowsContext } from "@/lib/narrow";
import { cn } from "@/lib/utils";

const buttonVariants = cva(
  "inline-flex shrink-0 items-center justify-center gap-2 rounded-md text-sm font-medium whitespace-nowrap transition-colors outline-none focus-visible:ring-[3px] focus-visible:ring-ring/50 disabled:pointer-events-none disabled:opacity-50",
  {
    variants: {
      variant: {
        default: "bg-primary text-primary-foreground hover:bg-primary/90",
        secondary: "border bg-card hover:bg-accent hover:text-accent-foreground",
        tertiary:
          "border bg-secondary text-secondary-foreground hover:bg-secondary/70 disabled:border-transparent",
        destructive: "bg-destructive text-destructive-foreground hover:bg-destructive/90",
        ghost: "text-ink-muted hover:bg-accent hover:text-accent-foreground",
        link: "text-sage-ink underline-offset-4 hover:underline",
      },
      size: {
        default: "h-9 px-4 py-2",
        sm: "h-8 px-3",
        lg: "h-10 px-6",
        icon: "size-9",
        "icon-sm": "size-8",
        "icon-xs": "size-7",
      },
    },
    defaultVariants: {
      variant: "default",
      size: "default",
    },
  },
);

// The one button (docs/design/components.md, Components): `default` is the page's one main action, `secondary` the
// usual one (bordered), `tertiary` a quiet one (sunken fill, bordered), `destructive` the dangerous one. Every call to
// action has a fill or a border: `ghost` is for an icon-only button (an `icon*` size) and nothing else, `link` sits
// inside a sentence.

/**
 * A button. `pending` is its action in flight: the button is disabled, busy, and shows a spinner before its label
 * until the action settles, so a click always answers at once. Every button that calls the API passes it. `writes`
 * marks a call to action that changes the project (or opens the form that does): a `read` viewer sees it disabled,
 * with the public view's tooltip (`@/lib/access`). In a sheet of actions (`MoreActions`, `SheetRowsContext`) it is one
 * of the sheet's rows, the destructive one in the failed colour and apart, under a rule.
 */
function Button({
  className,
  variant,
  size,
  asChild = false,
  pending = false,
  writes = false,
  disabled,
  children,
  ...props
}: React.ComponentProps<"button"> &
  VariantProps<typeof buttonVariants> & {
    asChild?: boolean;
    pending?: boolean;
    writes?: boolean;
  }) {
  const readOnly = useReadOnly() && writes;
  const row = useContext(SheetRowsContext);
  const classes = row
    ? cn(SHEET_ROW, variant === "destructive" && "mt-1 rounded-t-none border-t text-status-failed")
    : cn(buttonVariants({ variant, size, className }));
  if (asChild) {
    return (
      <Slot className={classes} {...props}>
        {children}
      </Slot>
    );
  }
  const button = (
    <button
      className={classes}
      disabled={disabled === true || pending || readOnly}
      aria-busy={pending || undefined}
      {...props}
    >
      {pending && <LoaderCircle aria-hidden="true" className="size-4 shrink-0 animate-spin" />}
      {children}
    </button>
  );
  return readOnly ? <ReadOnlyHint>{button}</ReadOnlyHint> : button;
}

// eslint-disable-next-line react-refresh/only-export-components -- shadcn/ui exports the variants with the component
export { Button, buttonVariants };
