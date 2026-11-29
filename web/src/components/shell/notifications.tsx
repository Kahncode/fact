import { useQuery } from "@tanstack/react-query";
import { Link, useParams } from "@tanstack/react-router";

import { unresolvedCountQuery } from "@/api/queries";
import { HandBlob } from "@/components/hand-drawn";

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

function BellIcon() {
  return (
    <svg
      aria-hidden="true"
      viewBox="0 0 24 24"
      className="size-5"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9" />
      <path d="M10.3 21a1.94 1.94 0 0 0 3.4 0" />
    </svg>
  );
}

/**
 * The global inbox entry, like GitHub's notifications icon. Inside a project it opens the project's Inbox tab;
 * elsewhere the Home page, which leads with the inbox.
 */
export function NotificationsLink() {
  const { project } = useParams({ strict: false });
  const count = useQuery(unresolvedCountQuery);
  const label = count.data ? `Notifications, ${String(count.data)} unresolved` : "Notifications";
  const className =
    "relative grid size-9 shrink-0 place-items-center rounded-md text-ink hover:bg-accent focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none";
  const content = (
    <>
      <BellIcon />
      <UnresolvedBadge />
    </>
  );
  return project ? (
    <Link to="/$project/inbox" params={{ project }} aria-label={label} className={className}>
      {content}
    </Link>
  ) : (
    <Link to="/" aria-label={label} className={className}>
      {content}
    </Link>
  );
}
