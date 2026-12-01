import type { ComponentProps } from "react";

import { cn } from "@/lib/utils";

// The UI's one dropdown (docs/spec/11-ui-and-notifications.md, Look and feel): a native select (keyboard, screen
// readers and the open list come with it) drawn the same everywhere, with our own caret. `field`: a form or filter
// field, bordered on the card; `ghost`: a quiet control inside a toolbar (the inbox's sort).

const VARIANTS = {
  field: "h-8 border bg-card pr-7 pl-2.5 text-sm hover:border-ink-muted/50",
  ghost:
    "h-7 border border-transparent bg-transparent pr-6 pl-2 text-xs text-ink-muted hover:bg-accent hover:text-ink",
} as const;

export function Select({
  variant = "field",
  danger = false,
  className,
  ...props
}: ComponentProps<"select"> & {
  variant?: keyof typeof VARIANTS;
  /** Its value calls for attention (an urgent or high priority). */
  danger?: boolean;
}) {
  return (
    <span className={cn("relative inline-flex", variant === "field" && "min-w-0", className)}>
      <select
        {...props}
        className={cn(
          "w-full min-w-0 cursor-pointer appearance-none rounded-md transition-colors focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none disabled:cursor-default disabled:opacity-60",
          VARIANTS[variant],
          danger && "border-status-failed/40 font-medium text-status-failed",
        )}
      />
      <svg
        aria-hidden="true"
        viewBox="0 0 16 16"
        className="pointer-events-none absolute top-1/2 right-2 size-3.5 -translate-y-1/2 text-ink-muted"
        fill="currentColor"
      >
        <path d="M4 6l4 4 4-4z" />
      </svg>
    </span>
  );
}
