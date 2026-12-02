import type { ComponentProps } from "react";

import { fieldVariants } from "@/components/ui/field";
import { cn } from "@/lib/utils";

// The UI's one dropdown (docs/web/design/DESIGN.md, Components): a native select (keyboard, screen readers and the
// open list come with it) drawn the same everywhere, with our own caret. `field`: a form or filter field, the field
// recipe (32 px, `size="default"` 36 px in a form); `ghost`: a quiet control inside a toolbar (the inbox's sort).

const GHOST =
  "h-7 rounded-md border border-transparent bg-transparent pl-2 text-xs text-ink-muted transition-colors hover:bg-accent hover:text-ink focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none disabled:cursor-default disabled:opacity-60";

export function Select({
  variant = "field",
  size = "sm",
  danger = false,
  className,
  ...props
}: Omit<ComponentProps<"select">, "size"> & {
  variant?: "field" | "ghost";
  size?: "default" | "sm";
  /** Its value calls for attention (an urgent or high priority). */
  danger?: boolean;
}) {
  return (
    <span className={cn("relative inline-flex", variant === "field" && "min-w-0", className)}>
      <select
        {...props}
        className={cn(
          "w-full min-w-0 cursor-pointer appearance-none",
          variant === "field" ? [fieldVariants({ size }), "pr-7"] : [GHOST, "pr-6"],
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
