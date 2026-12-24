import { Link } from "@tanstack/react-router";

import { Icon } from "@/components/icons";
import { useInboxCount, useYourTurnCount } from "@/components/shell/tabs";
import { Button } from "@/components/ui/button";
import { CountBadge } from "@/components/ui/count-badge";

// The header's icons for what waits on you in every project, from every page: the inbox, then the chats.

/** Where a header icon's count sits: over its corner. */
const CORNER = "absolute -top-2 -right-2.5";

/** The unresolved count in a hand-drawn badge; nothing while there is none. */
export function UnresolvedBadge() {
  const count = useInboxCount();
  if (count === 0) return null;
  return <CountBadge data-testid="unresolved-badge" value={count} className={CORNER} />;
}

/** The global inbox entry, like GitHub's notifications icon: your inbox across projects (`/inbox`), from every page. */
export function NotificationsLink() {
  const count = useInboxCount();
  return (
    <Button asChild variant="ghost" size="icon-sm" className="relative">
      <Link
        to="/inbox"
        aria-label={count ? `Notifications, ${String(count)} unresolved` : "Notifications"}
      >
        <Icon name="inbox" className="size-5" />
        <UnresolvedBadge />
      </Link>
    </Button>
  );
}

/** The global chats entry: Home's Chats (`/chats`), with how many chats of every project wait on you (Your turn). */
export function ChatsLink() {
  const count = useYourTurnCount(undefined);
  return (
    <Button asChild variant="ghost" size="icon-sm" className="relative">
      <Link to="/chats" aria-label={count ? `Chats, ${String(count)} your turn` : "Chats"}>
        <Icon name="ai" className="size-5" />
        {count > 0 && <CountBadge value={count} className={CORNER} />}
      </Link>
    </Button>
  );
}
