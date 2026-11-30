import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "@tanstack/react-router";

import { unresolvedCountQuery } from "@/api/queries";
import { HandBlob } from "@/components/hand-drawn";
import { Icon } from "@/components/icons";

/** The unresolved count in a hand-drawn badge; nothing while there is none. */
export function UnresolvedBadge() {
  const count = useQuery(unresolvedCountQuery);
  if (!count.data) {
    return null;
  }
  return (
    <span
      data-testid="unresolved-badge"
      className="absolute -top-1.5 -right-2 grid h-5 min-w-5 place-items-center px-1 font-mono text-[11px] leading-none font-bold text-ink"
    >
      <HandBlob />
      <span className="relative">{count.data > 99 ? "99+" : count.data}</span>
    </span>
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
