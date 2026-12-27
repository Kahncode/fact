import { useQuery } from "@tanstack/react-query";

import { projectQuery, versionQuery } from "@/api/queries";
import { fixErrorMessage } from "@/components/agent-prompt/default-messages";
import type { Fix } from "@/components/needs-you/fix-message";
import { EditButton } from "@/components/settings/edit-button";

/**
 * Fix with AI, on a problem of the project's `.fact/` (docs/spec/project-problems.md, Refusals): the project's AI edit
 * started on the problem, or its prompt for the person's agent. An admin's. Off until the factory's version is
 * known, so the message always holds it.
 */
export function FixWithAi({ project, fix }: { project: string; fix: Fix }) {
  const known = useQuery(projectQuery(project)).data;
  const factVersion = useQuery(versionQuery).data?.fact_version;
  if (!known) return null;
  return (
    <EditButton
      project={project}
      label="Fix with AI"
      message={factVersion && fixErrorMessage({ ...fix, home: known.home_repo, factVersion })}
      about={{ fix }}
      variant="destructive"
      size="sm"
    />
  );
}
