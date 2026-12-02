import { Link } from "@tanstack/react-router";

import { Callout } from "@/components/ui/callout";

// The banner of a paused project (docs/spec/11-ui-and-notifications.md, Home): at the top of every page of the project.

/** The top of every page of a paused project. */
export function PausedBanner({ project }: { project: string }) {
  return (
    <Callout
      banner
      tone="attention"
      icon="held"
      role="status"
      className="sm:px-6"
      actions={
        <Link
          to="/projects/$project/settings"
          params={{ project }}
          className="text-sage-ink hover:underline"
        >
          Resume in Settings
        </Link>
      }
    >
      <span className="font-semibold">Paused.</span> No new tasks start in {project}; runs in
      progress continue.
    </Callout>
  );
}
