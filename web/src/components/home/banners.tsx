import { Link } from "@tanstack/react-router";

import { Icon } from "@/components/icons";

// The banner of a paused project (docs/spec/11-ui-and-notifications.md, Home): at the top of every page of the project.

/** The top of every page of a paused project. */
export function PausedBanner({ project }: { project: string }) {
  return (
    <div
      role="status"
      className="flex flex-wrap items-center gap-x-3 gap-y-1 border-b border-status-waiting/50 bg-status-waiting/15 px-4 py-2 text-sm sm:px-6"
    >
      <Icon name="held" className="text-ink" />
      <span>
        <span className="font-semibold">Paused</span>: the scheduler starts none of {project}'s
        tasks; runs going on continue.
      </span>
      <Link
        to="/projects/$project/settings"
        params={{ project }}
        className="text-sage-ink hover:underline"
      >
        Resume in Settings
      </Link>
    </div>
  );
}
