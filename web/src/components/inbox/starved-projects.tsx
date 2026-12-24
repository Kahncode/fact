import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { Icon } from "@/components/icons";
import { NARROW_LIST } from "@/components/inbox/narrow-row";
import { Tag } from "@/components/ui/chip";
import { cn } from "@/lib/utils";

// A project with nothing to start is something to act on: feed its queue (docs/spec/ui-home.md, Home's Inbox). It is
// not a stored notification but read from state (`starved`, which the API decides), so it goes once a task is next up
// or a run starts. Its row opens the project's Queue, whose held groups show what could be released.

type Project = Schemas["ProjectOut"];

/** One row per starved project, linking to its Queue. */
export function StarvedProjectRows({
  projects,
  showProject,
}: {
  projects: readonly Project[];
  showProject: boolean;
}) {
  if (projects.length === 0) return null;
  return (
    <ul aria-label="Starved projects" className={cn("flex flex-col gap-0.5", NARROW_LIST)}>
      {projects.map((each) => (
        <li key={each.id}>
          <Link
            to="/projects/$project/tasks"
            params={{ project: each.name }}
            className="flex w-full min-w-0 items-start gap-3 rounded-md px-3 py-2 text-left transition-colors hover:bg-paper-sunken/60 focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
          >
            <Icon name="queue" className="mt-0.5 size-5 shrink-0 text-status-waiting" />
            <span className="flex min-w-0 flex-1 flex-col">
              <span className="truncate text-sm font-semibold text-ink">Nothing is running</span>
              <span className="text-xs text-ink-muted">The queue is empty.</span>
              {showProject && (
                <span className="mt-1 flex">
                  <Tag muted>{each.name}</Tag>
                </span>
              )}
            </span>
          </Link>
        </li>
      ))}
    </ul>
  );
}
