import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { projectsQuery } from "@/api/queries";
import { NeedsYou } from "@/components/needs-you/needs-you";

type Run = Schemas["RunDetail"];

// What a run needs from a person (`RunDetail.needs`), on its page and in the panel of the step that waits on it.

function useProjectName(run: Run, project: string | undefined): string | undefined {
  const projects = useQuery({ ...projectsQuery, enabled: project === undefined });
  return project ?? projects.data?.find((each) => each.id === run.project_id)?.name;
}

export function RunNeedsYou({ run, project }: { run: Run; project: string | undefined }) {
  const name = useProjectName(run, project);
  return run.needs ? <NeedsYou need={run.needs} run={run} here={run.id} project={name} /> : null;
}
