import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { Icon } from "@/components/icons";

type Project = Schemas["ProjectOut"];

// Home's banners (docs/spec/11-ui-and-notifications.md, Home): the states that hold a project's new runs (paused). A
// runner waiting out its usage limit shows on the Tasks page and the factory Settings page's Runners section.

function Banner({ children }: { children: ReactNode }) {
  return (
    <div
      role="status"
      className="flex flex-wrap items-center gap-x-3 gap-y-1 rounded-md border border-status-waiting/50 bg-card px-4 py-3 text-sm"
    >
      <span aria-hidden="true" className="size-2.5 shrink-0 rounded-full bg-status-waiting" />
      {children}
    </div>
  );
}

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
      <Link to="/$project/settings" params={{ project }} className="text-sage-ink hover:underline">
        Resume in Settings
      </Link>
    </div>
  );
}

/**
 * The banners of the projects shown: each paused one's (unless `paused` is false: a project's pages show their own,
 * `PausedBanner`).
 */
export function HeldBanners({
  projects,
  paused: showPaused = true,
}: {
  projects: readonly Project[];
  paused?: boolean;
}) {
  const paused = showPaused ? projects.filter((project) => (project.held ?? []).length > 0) : [];
  if (paused.length === 0) return null;
  return (
    <section aria-label="What holds new runs" className="flex flex-col gap-2">
      {paused.map((project) => (
        <Banner key={project.name}>
          <span>
            <span className="font-medium">{project.name}</span> is paused: the scheduler starts none
            of its tasks (Run now still does).
          </span>
          <Link
            to="/$project/settings"
            params={{ project: project.name }}
            className="text-sage-ink hover:underline"
          >
            Settings
          </Link>
        </Banner>
      ))}
    </section>
  );
}
