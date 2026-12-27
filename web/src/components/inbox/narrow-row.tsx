import type { ReactNode } from "react";

import { RelativeTime } from "@/components/relative-time";
import { Tag } from "@/components/ui/chip";
import { isHigh } from "@/lib/tasks-search";
import { cn } from "@/lib/utils";

/** A list of these rows on a narrow window: one card, a rule between its rows. */
export const NARROW_LIST =
  "max-lg:gap-0 max-lg:divide-y max-lg:rounded-md max-lg:border max-lg:bg-card";

/**
 * What a row that waits on the person says on a narrow window (docs/design/patterns.md, The narrow layout), in the
 * Inbox and on Home: its title whole, on the full width; what it asks; then one muted line, its project, its need or
 * notification type, its priority and its age.
 */
export function NarrowRowBody({
  title,
  ask,
  label,
  project,
  priority,
  at,
  unread,
  quiet = false,
}: {
  title: ReactNode;
  ask: string;
  label: string;
  project?: string | undefined;
  priority?: string | null | undefined;
  at: string;
  unread: boolean;
  quiet?: boolean;
}) {
  return (
    <span className="flex min-w-0 flex-1 flex-col gap-0.5">
      <span
        className={cn(
          "text-sm wrap-anywhere",
          quiet ? "text-ink-muted" : "text-ink",
          unread && !quiet ? "font-semibold" : "font-medium",
        )}
      >
        {title}
      </span>
      {ask && (
        <span className="line-clamp-2 text-xs wrap-anywhere text-muted-foreground">{ask}</span>
      )}
      <span className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
        {project && <Tag muted>{project}</Tag>}
        <span>{label}</span>
        {priority && (
          <span className={cn("font-mono", isHigh(priority) && "font-semibold text-status-failed")}>
            {priority}
          </span>
        )}
        <RelativeTime value={at} />
      </span>
    </span>
  );
}
