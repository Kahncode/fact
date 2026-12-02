import type { ComponentProps, ReactNode } from "react";

import { cn } from "@/lib/utils";

// A filter toggle (docs/web/design/DESIGN.md, Components): square, 32 px, bordered on the card; pressed it takes the
// selected row's `sage-soft` with a `sage-ink` border. An optional count follows in mono.

export function FilterChip({
  pressed,
  count,
  className,
  children,
  ...props
}: Omit<ComponentProps<"button">, "type"> & {
  pressed: boolean;
  /** How many items the filter holds, in mono after the label. */
  count?: ReactNode;
}) {
  return (
    <button
      type="button"
      aria-pressed={pressed}
      {...props}
      className={cn(
        "inline-flex h-8 shrink-0 items-center gap-1.5 rounded-md border bg-card px-2.5 text-sm whitespace-nowrap transition-colors hover:bg-accent focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none disabled:pointer-events-none disabled:opacity-50 [&_svg]:size-4 [&_svg]:shrink-0",
        pressed && "border-sage-ink bg-sage-soft font-medium hover:bg-sage-soft",
        className,
      )}
    >
      {children}
      {/* a flex container drops the space from the layout; it keeps the accessible name apart */}
      {count !== undefined && " "}
      {count !== undefined && (
        <span className="font-mono text-xs font-bold text-ink-muted">{count}</span>
      )}
    </button>
  );
}
