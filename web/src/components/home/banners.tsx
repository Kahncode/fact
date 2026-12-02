import { Link, useLocation } from "@tanstack/react-router";

import { Callout } from "@/components/ui/callout";
import { useReadOnly } from "@/lib/access";
import { LOGIN_PATH } from "@/lib/session";

// The banners at the top of every page of a project (docs/spec/11-ui-and-notifications.md, Home and Public view): a
// paused project's, and a public project's seen read only.

/** The top of every page of a paused project; Resume is in Settings, which a `read` viewer has not. */
export function PausedBanner({ project }: { project: string }) {
  const readOnly = useReadOnly();
  return (
    <Callout
      banner
      tone="attention"
      icon="held"
      role="status"
      className="sm:px-6"
      actions={
        !readOnly && (
          <Link
            to="/projects/$project/settings"
            params={{ project }}
            className="text-sage-ink hover:underline"
          >
            Resume in Settings
          </Link>
        )
      }
    >
      <span className="font-semibold">Paused.</span> No new tasks start in {project}; runs in
      progress continue.
    </Callout>
  );
}

/** The top of every page of a public project its viewer only reads: Sign in comes back to this page. */
export function PublicViewBanner() {
  const { href } = useLocation();
  return (
    <Callout
      banner
      tone="neutral"
      icon="makePublic"
      role="status"
      className="sm:px-6"
      actions={
        <Link to={LOGIN_PATH} search={{ redirect: href }} className="text-sage-ink hover:underline">
          Sign in
        </Link>
      }
    >
      <span className="font-semibold">Public view, read only.</span> Sign in to interact.
    </Callout>
  );
}
