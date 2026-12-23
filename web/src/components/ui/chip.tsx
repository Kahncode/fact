import type { ReactNode } from "react";

import { StatusDot } from "@/components/ui/status-dot";
import type { Status } from "@/lib/status";
import { cn } from "@/lib/utils";

// The UI's two small labels (docs/design/components.md, Components): a status chip says where something stands (a
// run, a task, a project), a tag names a label. Both are square, as everything is: no pills.

/** Where something stands: its status dot and its words, in a square chip. */
export function StatusChip({
  status,
  size = "default",
  pulse = false,
  className,
  children,
}: {
  status: Status;
  size?: "default" | "sm";
  /** It is going on now (the planner thinking): its dot pulses. */
  pulse?: boolean;
  className?: string;
  children: ReactNode;
}) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-md border bg-card font-medium whitespace-nowrap",
        size === "sm" ? "gap-1.5 px-2 py-0.5 text-xs" : "gap-2 px-2.5 py-1",
        className,
      )}
    >
      <StatusDot status={status} size={size === "sm" ? 8 : 12} pulse={pulse} />
      {children}
    </span>
  );
}

/** A label, as the tracker names it. */
export function Tag({ muted = false, children }: { muted?: boolean; children: ReactNode }) {
  return (
    <span
      className={cn(
        "inline-block rounded-md border px-1.5 font-mono text-xs leading-5",
        muted ? "text-muted-foreground" : "bg-card",
      )}
    >
      {children}
    </span>
  );
}

/** A key cap (`?`, `g p`): square, 4 px corners, as a mark inside a control. */
export function Kbd({ className, children }: { className?: string; children: ReactNode }) {
  return (
    <kbd
      className={cn(
        // no keyboard hints on a narrow window (docs/design/patterns.md, The narrow layout)
        "inline-block min-w-5 rounded-xs border border-b-2 bg-card px-1 text-center font-mono text-xs leading-[18px] text-ink-muted max-lg:hidden",
        className,
      )}
    >
      {children}
    </kbd>
  );
}
