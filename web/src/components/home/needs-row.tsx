import { Link, type LinkProps } from "@tanstack/react-router";
import type { ReactNode } from "react";

import type { Task } from "@/api/task-queries";
import { ProjectChip } from "@/components/home/home-row";
import { askOf, lookOf, type InboxRow } from "@/components/inbox/model";
import { NarrowRowBody } from "@/components/inbox/narrow-row";
import { AskLine, NotificationTypeIcon } from "@/components/inbox/notification-type-icon";
import { RelativeTime } from "@/components/relative-time";
import { useNarrow } from "@/lib/narrow";
import { shortKey } from "@/lib/task-key";
import { isHigh } from "@/lib/tasks-search";
import { cn } from "@/lib/utils";

// One row of what waits on a person, on a project's home (its Inbox) and on the user home (Needs you): the whole row
// opens it where its card holds the action, so it has no button of its own (docs/spec/ui-home.md, Home).

/** What a row shows: an inbox item's (`InboxNeedsRow`), or on the user home a chat's or a project's problem. */
export function NeedsRow({
  link,
  icon,
  title,
  label,
  ask,
  project,
  taskKey,
  priority,
  at,
  unread,
  unseen = false,
}: {
  link: LinkProps;
  icon: ReactNode;
  title: ReactNode;
  /** What it waits for ("Needs instruction", "Your turn"), then what it asks. */
  label: string;
  ask: string;
  /** The project it names, across projects. */
  project?: string | undefined;
  taskKey?: string | null | undefined;
  priority?: string | undefined;
  at: string;
  unread: boolean;
  /** Laid out but not shown, nor reachable: a row past those that fit (`useFitRows`). */
  unseen?: boolean;
}) {
  const narrow = useNarrow();
  return (
    <li style={unseen ? { visibility: "hidden" } : undefined}>
      <Link
        {...link}
        className="flex min-w-0 items-start gap-2.5 rounded-md px-2.5 py-2 hover:bg-paper-sunken/50"
      >
        {icon}
        {narrow ? (
          <NarrowRowBody {...{ title, ask, label, project, priority, at, unread }} />
        ) : (
          <>
            <span className="flex min-w-0 flex-1 flex-col">
              <span
                className={cn(
                  "truncate text-sm text-ink",
                  unread ? "font-semibold" : "font-medium",
                )}
              >
                {title}
              </span>
              <AskLine label={label} ask={ask} />
              <span className="mt-0.5 flex items-center gap-1.5 text-xs">
                {project && <ProjectChip name={project} />}
                {taskKey && <span className="font-mono text-sage-ink">{shortKey(taskKey)}</span>}
              </span>
            </span>
            <span className="flex shrink-0 flex-col items-end gap-1 text-xs text-muted-foreground">
              {priority && (
                <span
                  className={cn(
                    "font-mono",
                    isHigh(priority) && "font-semibold text-status-failed",
                  )}
                >
                  {priority}
                </span>
              )}
              <RelativeTime value={at} />
            </span>
          </>
        )}
      </Link>
    </li>
  );
}

/** An inbox row's: `link` opens its newest item in the inbox. */
export function InboxNeedsRow({
  row,
  task,
  project,
  linkTo,
  unseen,
}: {
  row: InboxRow;
  task: Task | undefined;
  project?: string | undefined;
  linkTo: (item: number) => LinkProps;
  unseen?: boolean;
}) {
  const [item] = row.items;
  if (!item) return null;
  return (
    <NeedsRow
      link={linkTo(item.id)}
      icon={<NotificationTypeIcon item={item} />}
      title={[task?.title, row.taskKey].find(Boolean) ?? item.title}
      label={lookOf(item).label}
      ask={askOf(item)}
      project={project}
      taskKey={row.taskKey}
      priority={task?.priority}
      at={item.created_at}
      unread={row.items.some((each) => each.read_at === null)}
      unseen={unseen ?? false}
    />
  );
}
