import { Link, useLocation } from "@tanstack/react-router";

import { CHATS_ICON_ID } from "@/components/chats/chat-popup";
import { useNewOver } from "@/components/chats/new-over";
import { Icon } from "@/components/icons";
import { useInboxCount, useYourTurnCount } from "@/components/shell/tabs";
import { Button } from "@/components/ui/button";
import { CountBadge } from "@/components/ui/count-badge";
import { closePopup, isChatsPath, usePopup } from "@/lib/chat-popup";
import { useNarrow } from "@/lib/narrow";
import { usePage } from "@/lib/page-about";
import { useLastChat, useShowChat } from "@/lib/show-chat";
import { cn } from "@/lib/utils";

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

/**
 * The chats icon, with how many chats of every project wait on you (Your turn): it opens and closes a chat over the page
 * (`ChatPopup`), full screen on a narrow window. On a page of no project (Home, the inbox), which a chat could not be
 * about, and on the Chats pages, it goes to Home's Chats; a chat that followed the person there it still closes.
 */
export function ChatsIcon({ className }: { className?: string }) {
  const count = useYourTurnCount(undefined);
  const { pathname } = useLocation();
  const narrow = useNarrow();
  const { open } = usePopup();
  const show = useShowChat();
  const last = useLastChat();
  const { start } = useNewOver();
  const { project } = usePage();
  const label = count ? `Chats, ${String(count)} your turn` : "Chats";
  const face = (
    <>
      <Icon name="ai" className="size-5" />
      {count > 0 && <CountBadge value={count} className={cn(CORNER, narrow && "top-0 right-0")} />}
    </>
  );
  const onChats = isChatsPath(pathname);
  const shown = open && !narrow && !onChats;
  if (onChats || project === undefined)
    return (
      <Button asChild variant="ghost" size="icon-sm" className={cn("relative", className)}>
        <Link
          id={CHATS_ICON_ID}
          to="/chats"
          aria-label={label}
          onClick={(event) => {
            if (!shown) return;
            event.preventDefault();
            closePopup();
          }}
        >
          {face}
        </Link>
      </Button>
    );
  const toggle = async () => {
    if (shown) {
      closePopup();
      return;
    }
    const chat = await last();
    if (chat) show(chat);
    else start();
  };
  return (
    <Button
      id={CHATS_ICON_ID}
      variant="ghost"
      size="icon-sm"
      className={cn("relative", className)}
      aria-label={label}
      aria-haspopup="dialog"
      aria-expanded={shown}
      onClick={() => void toggle()}
    >
      {face}
    </Button>
  );
}
