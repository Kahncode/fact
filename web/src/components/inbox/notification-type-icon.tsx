import { Icon } from "@/components/icons";
import { lookOf, type Notification } from "@/components/inbox/model";
import type { IconName } from "@/lib/icons";
import { cn } from "@/lib/utils";

// What an inbox item is, at a glance: its need's icon (Needs human action, Needs instruction), else its notification
// type's, on a tinted square (`lookOf`), the same in the inbox, on Home and on the Needs you card. Its name is the label
// beside it, so the icon is decoration for a screen reader.

type Looked = Pick<Notification, "notification_type" | "human_need" | "run_id">;

/** An icon on its tinted square, `label` naming it on hover. */
export function IconTile({
  icon,
  tone,
  label,
  className,
}: {
  icon: IconName;
  tone: string;
  label: string;
  className?: string | undefined;
}) {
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

export function NotificationTypeIcon({ item, className }: { item: Looked; className?: string }) {
  return <IconTile {...lookOf(item)} className={className} />;
}

/** What a row waits for in bold (its need or notification type, a chat's turn), then what it asks: under its title. */
export function AskLine({ label, ask }: { label: string; ask: string }) {
  return (
    <span className="truncate text-xs text-muted-foreground">
      <span className="font-semibold">{label}</span>
      {ask && ` · ${ask}`}
    </span>
  );
}
