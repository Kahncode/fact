import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

// A segmented control: a few mutually exclusive choices side by side in one sunken track, the chosen one raised. The
// Tasks tab's view (Queue | All tasks) and the inbox's filters. The chosen one's radius is the track's less its
// padding (a mark inside a control, `rounded-xs`). Each choice is a button with `aria-pressed`.

export interface Segment<T extends string> {
  id: T;
  label: string;
  /** Shown after the label in mono, such as how many items the choice holds. */
  count?: ReactNode;
}

export function Segmented<T extends string>({
  label,
  segments,
  value,
  onChange,
  disabled = false,
  compact = false,
  className,
}: {
  /** The group's accessible name. */
  label: string;
  segments: readonly Segment<T>[];
  value: T;
  onChange: (value: T) => void;
  /** Every choice disabled, such as while a change is saved. */
  disabled?: boolean;
  /** Tighter choices, for a panel as narrow as the chat list. */
  compact?: boolean;
  className?: string;
}) {
  return (
    <div
      role="group"
      aria-label={label}
      className={cn("inline-flex max-w-full gap-0.5 rounded-md bg-paper-sunken p-0.5", className)}
    >
      {segments.map((segment) => {
        const active = segment.id === value;
        return (
          <button
            key={segment.id}
            type="button"
            aria-pressed={active}
            disabled={disabled}
            onClick={() => {
              onChange(segment.id);
            }}
            className={cn(
              "inline-flex items-center rounded-xs py-1 text-sm whitespace-nowrap transition-colors focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none disabled:opacity-60",
              compact ? "gap-1 px-1.5" : "gap-1.5 px-3",
              active ? "bg-card font-medium text-ink shadow-sm" : "text-ink-muted hover:text-ink",
            )}
          >
            {segment.label}
            {/* a flex container drops the space from the layout; it keeps the accessible name apart */}
            {segment.count !== undefined && " "}
            {segment.count !== undefined && (
              <span className="font-mono text-xs font-bold">{segment.count}</span>
            )}
          </button>
        );
      })}
    </div>
  );
}
