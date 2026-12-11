import { Icon } from "@/components/icons";
import { lookOf, type Notification } from "@/components/inbox/model";
import { cn } from "@/lib/utils";

// What an inbox item is, at a glance: its need's icon (Needs human action, Needs instruction), else its notification
// type's, on a tinted square (`lookOf`), the same in the inbox, on Home and on the Needs you card. Its name is the label
// beside it, so the icon is decoration for a screen reader.

type Looked = Pick<Notification, "notification_type" | "human_need" | "run_id">;

export function NotificationTypeIcon({ item, className }: { item: Looked; className?: string }) {
  const { icon, tone, label } = lookOf(item);
  return (
    <span
      aria-hidden="true"
      title={label}
      className={cn("grid size-6 shrink-0 place-items-center rounded-md", tone, className)}
    >
      <Icon name={icon} className="size-3.5" />
    </span>
  );
}

/** The item's need or notification type in bold, then what it needs: the muted line under a row's title. */
export function NotificationTypeLine({ item, ask }: { item: Looked; ask: string }) {
  return (
    <span className="truncate text-xs text-muted-foreground">
      <span className="font-semibold">{lookOf(item).label}</span> · {ask}
    </span>
  );
}
