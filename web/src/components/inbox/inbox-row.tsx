import type { Task } from "@/api/task-queries";
import { askOf, KIND_DOT, type InboxRow } from "@/components/inbox/model";
import { RelativeTime } from "@/components/relative-time";
import { cn } from "@/lib/utils";

// One row of the inbox (direction A, a quiet list): a dot by kind, the task's title (bold while unread) over what its
// newest item needs, and its priority over its age at the right. No border: hover is a light fill, the opened row a
// soft sage one.

export function InboxRowView({
  row,
  task,
  active,
  opened,
  onOpen,
}: {
  row: InboxRow;
  task: Task | undefined;
  /** Where `j`/`k` stand. */
  active: boolean;
  opened: boolean;
  onOpen: () => void;
}) {
  const [item] = row.items;
  if (!item) return null;
  const unread = row.items.some((each) => each.read_at === null);
  const title = [task?.title, row.taskKey].find(Boolean) ?? item.title; // an untitled task shows its key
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
        )}
      >
        <span
          aria-hidden="true"
          className={cn(
            "mt-1.5 size-2 shrink-0 rounded-full",
            KIND_DOT[item.kind] ?? "bg-status-queued",
          )}
        />
        <span className="flex min-w-0 flex-1 flex-col">
          <span className={cn("truncate text-sm", unread ? "font-semibold text-ink" : "text-ink")}>
            {title}
          </span>
          <span className="truncate text-xs text-muted-foreground">{askOf(item)}</span>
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
