import type { ReactNode } from "react";

import { cn } from "@/lib/utils";

// The UI's two small labels (docs/spec/11-ui-and-notifications.md, Look and feel): a status chip says where something
// stands (a run, a task, a project), a tag names a label. Both are square, as the design's cards and buttons are; a
// round pill is a control (a filter chip, a segmented choice), never a status.

/** Where something stands: its tone's dot and its words, in a square chip. `tone` is a `bg-status-*` class. */
export function StatusChip({
  tone,
  size = "default",
  className,
  children,
}: {
  tone: string;
  size?: "default" | "sm";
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
      <span
        aria-hidden="true"
        className={cn("shrink-0 rounded-full", size === "sm" ? "size-2" : "size-3", tone)}
      />
      {children}
    </span>
  );
}

/** A label, as the tracker names it. */
export function Tag({ muted = false, children }: { muted?: boolean; children: ReactNode }) {
  return (
    <span
      className={cn(
        "inline-block rounded-sm border px-1.5 font-mono text-xs leading-5",
        muted ? "text-muted-foreground" : "bg-card",
      )}
    >
      {children}
    </span>
  );
}
