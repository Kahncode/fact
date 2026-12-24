import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { projectsQuery } from "@/api/queries";
import { allowed, useAllowed } from "@/lib/access";

// The projects with nothing to start (`StarvedProjectRows`, `starved-projects.tsx`): the API says which (`starved`).

type Project = Schemas["ProjectOut"];

/**
 * The starved projects of `project`'s scope the viewer may write to. A reader of `project` has none, so nothing is
 * read for them.
 */
export function useStarvedProjects(project: string | undefined): Project[] {
  const { write } = useAllowed();
  const projects = useQuery({ ...projectsQuery, enabled: write });
  return (projects.data ?? []).filter(
    (each) =>
      each.starved &&
      (project === undefined || each.name === project) &&
      allowed({ access: each.access, signedIn: true }).write &&
      !each.name.startsWith("_"),
  );
}
