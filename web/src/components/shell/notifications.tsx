import { Link } from "@tanstack/react-router";

import { Icon } from "@/components/icons";
import { useInboxCount } from "@/components/shell/tabs";
import { CountBadge } from "@/components/ui/count-badge";

/** The unresolved count in a hand-drawn badge; nothing while there is none. */
export function UnresolvedBadge() {
  const count = useInboxCount();
  if (count === 0) return null;
  return (
    <CountBadge
      data-testid="unresolved-badge"
      value={count}
      className="absolute -top-2 -right-2.5"
    />
  );
}

/** The global inbox entry, like GitHub's notifications icon: your inbox across projects (`/inbox`), from every page. */
export function NotificationsLink() {
  const count = useInboxCount();
  return (
    <Link
      to="/inbox"
      aria-label={count ? `Notifications, ${String(count)} unresolved` : "Notifications"}
      className="relative grid size-9 shrink-0 place-items-center rounded-md text-ink hover:bg-accent focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
    >
      <Icon name="inbox" className="size-5" />
      <UnresolvedBadge />
    </Link>
  );
}
