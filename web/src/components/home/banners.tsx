import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { apiDate, formatExact, formatUntil } from "@/lib/format";

type Project = Schemas["ProjectOut"];

// Home's banners (docs/spec/11-ui-and-notifications.md, Home): the states that hold a project's new runs, paused or
// "waiting for the Claude usage limit until <time>". The usage gate holds every project alike, so it is one banner
// even across projects.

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

function UsageBanner({ held }: { held: Schemas["RunsHeld"] }) {
  const date = held.until ? apiDate(held.until) : undefined;
  return (
    <Banner>
      <span>
        Waiting for the Claude usage limit
        {date && (
          <>
            {" until "}
            <time dateTime={date.toISOString()} title={formatExact(date)} className="font-medium">
              {formatUntil(date)}
            </time>
          </>
        )}
        : no new run starts before then.
      </span>
      {held.detail && <span className="text-muted-foreground">{held.detail}</span>}
    </Banner>
  );
}

/** The banners of the projects shown: each paused one's, then the usage limit's, once. */
export function HeldBanners({ projects }: { projects: readonly Project[] }) {
  const paused = projects.filter((project) => project.held?.some((h) => h.reason === "paused"));
  const usage = projects.flatMap((project) => project.held ?? []).find((h) => h.reason === "usage");
  if (paused.length === 0 && !usage) return null;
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
      {usage && <UsageBanner held={usage} />}
    </section>
  );
}
