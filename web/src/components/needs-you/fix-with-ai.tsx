import { useQuery } from "@tanstack/react-query";

import { projectQuery, versionQuery } from "@/api/queries";
import { fixMessage, type Fix } from "@/components/needs-you/fix-message";
import { EditButton } from "@/components/settings/edit-button";
import { isFactory } from "@/lib/factory";

/**
 * Fix with AI, on a problem of the project's `.fact/` (docs/spec/project-problems.md, Refusals): the project's AI edit
 * with the problem prefilled, or its prompt for the person's agent. An admin's. Off until the factory's version is
 * known, so the message always holds it; nothing for the factory project, whose `.fact/` ships with fact.
 */
export function FixWithAi({ project, fix }: { project: string; fix: Fix }) {
  const known = useQuery(projectQuery(project)).data;
  const factVersion = useQuery(versionQuery).data?.fact_version;
  if (!known || isFactory(project)) return null;
  return (
    <EditButton
      project={project}
      label="Fix with AI"
      message={factVersion && fixMessage({ ...fix, home: known.home_repo, factVersion })}
      about={{ fix }}
      variant="destructive"
      size="sm"
    />
  );
}
