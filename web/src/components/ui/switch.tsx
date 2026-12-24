import type { ComponentProps, ReactNode } from "react";

import { cn } from "@/lib/utils";

// A switch (docs/design/components.md, Components): a native checkbox with `role="switch"`, drawn as a square track
// (28×16, 4 px corners) that turns `sage` when on, its words on the left.

/** The switch as it looks, for a row that is the control itself (a `menuitemcheckbox`). */
export function SwitchTrack({ on, className }: { on: boolean; className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        "relative inline-flex h-4 w-7 shrink-0 rounded-xs transition-colors",
        on ? "bg-sage" : "bg-line",
        className,
      )}
    >
      <span
        className={cn(
          "absolute top-0.5 size-3 rounded-xs bg-paper-raised transition-[left]",
          on ? "left-3.5" : "left-0.5",
        )}
      />
    </span>
  );
}

export function Switch({
  className,
  children,
  ...props
}: Omit<ComponentProps<"input">, "type" | "role"> & {
  /** Its words, on the left of the track; without, it needs an `aria-label`. */
  children?: ReactNode;
}) {
  return (
    <label
      className={cn(
        "inline-flex cursor-pointer items-center justify-between gap-3 text-sm has-disabled:cursor-default has-disabled:opacity-60",
        className,
      )}
    >
      {children}
      <span className="relative inline-flex shrink-0">
        <input
          type="checkbox"
          role="switch"
          {...props}
          className="peer h-4 w-7 cursor-pointer appearance-none rounded-xs bg-line transition-colors checked:bg-sage focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none disabled:cursor-default"
        />
        <span
          aria-hidden="true"
          className="pointer-events-none absolute top-0.5 left-0.5 size-3 rounded-xs bg-paper-raised transition-[left] peer-checked:left-3.5"
        />
      </span>
    </label>
  );
}
