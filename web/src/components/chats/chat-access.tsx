import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";

import { projectsQuery } from "@/api/queries";
import { ProjectAccess } from "@/lib/access";

/**
 * A chat as its project's role sees it, where the page is not that project's (Home, the popup): a viewer's chat opens
 * read only, nothing marked read.
 */
export function ChatAccess({ project, children }: { project: string; children: ReactNode }) {
  const projects = useQuery(projectsQuery);
  const access = projects.data?.find((known) => known.name === project)?.access;
  return <ProjectAccess access={access}>{children}</ProjectAccess>;
}
