import type { Task } from "@/api/task-queries";
import {
  NotificationTypeIcon,
  NotificationTypeLine,
} from "@/components/inbox/notification-type-icon";
import { askOf, INFORMS, type InboxRow } from "@/components/inbox/model";
import { RelativeTime } from "@/components/relative-time";
import { Tag } from "@/components/ui/chip";
import { localTimes } from "@/lib/format";
import { cn } from "@/lib/utils";

// One row of the inbox (direction A, a quiet list): its newest item's notification type icon, the task's title (bold
// while unread) over the notification type and what it needs, and its priority over its age at the right. An item for
// information only is muted, a resolved one dimmed. No border: hover is a light fill, the opened row a soft sage one.

export function InboxRowView({
  row,
  task,
  project,
  active,
  opened,
  onOpen,
}: {
  row: InboxRow;
  task: Task | undefined;
  /** The project's name, shown as a chip when the list spans projects. */
  project?: string | undefined;
  /** Where `j`/`k` stand. */
  active: boolean;
  opened: boolean;
  onOpen: () => void;
}) {
  const [item] = row.items;
  if (!item) return null;
  const unread = row.items.some((each) => each.read_at === null);
  const quiet = INFORMS.has(item.notification_type);
  const resolved = item.resolved_at !== null;
  const title = [task?.title, row.taskKey].find(Boolean) ?? localTimes(item.title); // an untitled task shows its key
  const priority = task && (task.effective_priority ?? task.priority);
  const high = priority === "urgent" || priority === "high";
  return (
    <li>
      <button
        type="button"
        aria-current={opened ? "true" : undefined}
        data-row={row.key}
        onClick={onOpen}
        className={cn(
          "flex w-full min-w-0 items-start gap-3 rounded-md px-3 py-2 text-left transition-colors hover:bg-paper-sunken/60 focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none",
          active && !opened && "bg-paper-sunken/60",
          opened && "bg-sage-soft hover:bg-sage-soft",
          resolved && "opacity-60",
        )}
      >
        <NotificationTypeIcon notificationType={item.notification_type} />
        <span className="flex min-w-0 flex-1 flex-col">
          <span
            className={cn(
              "truncate text-sm",
              quiet ? "text-ink-muted" : "text-ink",
              unread && !quiet && "font-semibold",
            )}
          >
            {title}
          </span>
          <NotificationTypeLine notificationType={item.notification_type} ask={askOf(item)} />
          {project && (
            <span className="mt-1 flex">
              <Tag muted>{project}</Tag>
            </span>
          )}
        </span>
        <span className="flex shrink-0 flex-col items-end gap-0.5 text-xs text-muted-foreground">
          {priority && (
            <span className={cn("font-mono", high && "font-semibold text-status-failed")}>
              {priority}
            </span>
          )}
          <span className="whitespace-nowrap">
            <RelativeTime value={item.created_at} />
          </span>
        </span>
      </button>
    </li>
  );
}
