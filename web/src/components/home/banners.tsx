import { Link, useLocation } from "@tanstack/react-router";

import { Callout } from "@/components/ui/callout";
import { useAllowed } from "@/lib/access";
import { LOGIN_PATH } from "@/lib/session";

// The banners at the top of every page of a project (docs/spec/11-ui-and-notifications.md, Home and Public view): a
// paused project's, and a project seen read only: by an anonymous visitor of a public project, or by a signed-in viewer.

/** The top of every page of a paused project; Resume is in Settings, which only an admin has. */
export function PausedBanner({ project }: { project: string }) {
  const { admin } = useAllowed();
  return (
    <Callout
      banner
      tone="attention"
      icon="held"
      role="status"
      className="sm:px-6"
      actions={
        admin && (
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

/** The top of every page of a public project an anonymous visitor reads: Sign in comes back to this page. */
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

/** The top of every page of a project a signed-in person only reads: their access comes from GitHub, so no sign-in. */
export function ViewerBanner() {
  return (
    <Callout banner tone="neutral" icon="user" role="status" className="sm:px-6">
      <span className="font-semibold">Read only.</span> You can view this project. Your access comes
      from GitHub: write access to its repository lets you act here.
    </Callout>
  );
}
