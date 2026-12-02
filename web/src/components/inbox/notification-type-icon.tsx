import { Icon } from "@/components/icons";
import {
  NOTIFICATION_TYPE_ICONS,
  NOTIFICATION_TYPE_LABELS,
  OTHER_NOTIFICATION_TYPE,
} from "@/components/inbox/model";
import { cn } from "@/lib/utils";

// What an inbox item is, at a glance: its notification type's icon on a tinted square (`NOTIFICATION_TYPE_ICONS`), the
// same in the inbox, on Home and on the Needs you card. Its name is the label beside it, so the icon is decoration for
// a screen reader.

export function NotificationTypeIcon({
  notificationType,
  className,
}: {
  notificationType: string;
  className?: string;
}) {
  const { icon, tone } = NOTIFICATION_TYPE_ICONS[notificationType] ?? OTHER_NOTIFICATION_TYPE;
  return (
    <span
      aria-hidden="true"
      title={NOTIFICATION_TYPE_LABELS[notificationType] ?? notificationType}
      className={cn("grid size-6 shrink-0 place-items-center rounded-md", tone, className)}
    >
      <Icon name={icon} className="size-3.5" />
    </span>
  );
}

/** The notification type's name in bold, then what the item needs: the muted line under a row's title. */
export function NotificationTypeLine({
  notificationType,
  ask,
}: {
  notificationType: string;
  ask: string;
}) {
  return (
    <span className="truncate text-xs text-muted-foreground">
      <span className="font-semibold">
        {NOTIFICATION_TYPE_LABELS[notificationType] ?? notificationType}
      </span>{" "}
      · {ask}
    </span>
  );
}
