import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "@tanstack/react-router";

import { unresolvedCountQuery } from "@/api/queries";
import { Icon } from "@/components/icons";
import { CountBadge } from "@/components/ui/count-badge";

/** The unresolved count in a hand-drawn badge; nothing while there is none. */
export function UnresolvedBadge() {
  const count = useQuery(unresolvedCountQuery);
  if (!count.data) {
    return null;
  }
  return (
    <CountBadge
      data-testid="unresolved-badge"
      value={count.data}
      className="absolute -top-2 -right-2.5"
    />
  );
}

/**
 * The global inbox entry, like GitHub's notifications icon. Inside a project it opens the project's Inbox tab;
 * elsewhere your inbox across projects, on Home (`/`).
 */
export function NotificationsLink() {
  const { project } = useParams({ strict: false });
  const count = useQuery(unresolvedCountQuery);
  const label = count.data ? `Notifications, ${String(count.data)} unresolved` : "Notifications";
  const className =
    "relative grid size-9 shrink-0 place-items-center rounded-md text-ink hover:bg-accent focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none";
  const content = (
    <>
      <Icon name="inbox" className="size-5" />
      <UnresolvedBadge />
    </>
  );
  return project ? (
    <Link
      to="/projects/$project/inbox"
      params={{ project }}
      aria-label={label}
      className={className}
    >
      {content}
    </Link>
  ) : (
    <Link to="/" aria-label={label} className={className}>
      {content}
    </Link>
  );
}
