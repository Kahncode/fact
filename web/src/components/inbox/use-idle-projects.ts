import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { projectsQuery } from "@/api/queries";
import { useRunning } from "@/components/home/home-data";
import { allowed } from "@/lib/access";

// The projects running nothing (`IdleProjectRows`, `idle-projects.tsx`): read from state, never stored.

type Project = Schemas["ProjectOut"];

/** The projects of `project`'s scope that run nothing: active, not paused, writable by the viewer. */
export function useIdleProjects(project: string | undefined): Project[] {
  const projects = useQuery(projectsQuery);
  const { runs, rows } = useRunning(undefined);
  if (!projects.data || !runs.data) return [];
  const busy = new Set(rows.map((entry) => entry.run.project_id));
  return projects.data.filter(
    (each) =>
      (project === undefined || each.name === project) &&
      each.status === "active" &&
      !each.paused &&
      allowed({ access: each.access, signedIn: true }).inbox &&
      !each.name.startsWith("_") &&
      !busy.has(each.id),
  );
}
