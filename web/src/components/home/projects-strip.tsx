import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import { projectsQuery } from "@/api/queries";
import { needsYouRows, useOpenNotifications } from "@/components/home/home-data";
import { cn } from "@/lib/utils";

// Home's projects strip (docs/spec/11-ui-and-notifications.md, Home): a link to each project's Home with how many of its
// tasks need you, those needing you first; a paused project says so.

export function ProjectsStrip() {
  const projects = useQuery(projectsQuery);
  const open = useOpenNotifications(undefined);
  const counts = new Map<number, number>();
  for (const row of needsYouRows(open.data ?? [])) {
    const id = row.items[0]?.project_id;
    if (id != null) counts.set(id, (counts.get(id) ?? 0) + 1);
  }
  const shown = [...(projects.data ?? [])].sort(
    (a, b) => (counts.get(b.id) ?? 0) - (counts.get(a.id) ?? 0) || a.name.localeCompare(b.name),
  );
  if (shown.length === 0) return null;
  return (
    <nav aria-label="Projects" className="flex flex-wrap gap-2">
      {shown.map((project) => {
        const count = counts.get(project.id) ?? 0;
        return (
          <Link
            key={project.id}
            to="/$project"
            params={{ project: project.name }}
            className="inline-flex items-center gap-2 rounded-md border bg-card px-3 py-1.5 text-sm hover:bg-paper-sunken/50"
          >
            <span className="font-medium">{project.name}</span>
            {project.paused && <span className="text-xs text-status-waiting">paused</span>}
            <span
              className={cn("font-mono text-xs font-bold", count === 0 && "text-muted-foreground")}
            >
              {count}
              <span className="sr-only"> need you</span>
            </span>
          </Link>
        );
      })}
    </nav>
  );
}
