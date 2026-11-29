import { useQuery } from "@tanstack/react-query";

import { projectQuery } from "@/api/queries";
import { Page } from "@/components/page";
import { ProjectActions } from "@/components/settings/project-actions";
import { ProjectSection } from "@/components/settings/project-section";
import { WorkflowsSection } from "@/components/settings/workflows-section";
import { ErrorState, Loading } from "@/components/states";

/**
 * A project's Settings tab (docs/spec/11-ui-and-notifications.md, Project settings): its config is code in its
 * home's `.fact/`, shown read-only with a button that opens each file in GitHub's editor, and its controls.
 */
export function SettingsPage({ project }: { project: string }) {
  const detail = useQuery(projectQuery(project));
  return (
    <Page title="Settings">
      {detail.isPending && <Loading label="Loading settings…" />}
      {detail.isError && (
        <ErrorState message="Could not load the project." onRetry={() => void detail.refetch()} />
      )}
      {detail.data && (
        <>
          <ProjectActions project={detail.data} />
          <ProjectSection project={detail.data} />
          <WorkflowsSection project={detail.data} />
        </>
      )}
    </Page>
  );
}
