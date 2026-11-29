import { useQuery } from "@tanstack/react-query";

import { projectQuery } from "@/api/queries";
import { Page } from "@/components/page";
import { DangerZone } from "@/components/settings/danger-zone";
import { PROJECT_FILE, SettingsActions } from "@/components/settings/edit-on-github";
import { CheckAccess, SyncLabels } from "@/components/settings/project-actions";
import {
  ExperimentsSection,
  GeneralSection,
  RepositoriesSection,
  RunnerPoolSection,
} from "@/components/settings/project-section";
import { WorkflowsSection } from "@/components/settings/workflows-section";
import { ErrorState, Loading } from "@/components/states";

/**
 * A project's Settings tab (docs/spec/11-ui-and-notifications.md, Project settings): its config is code in its
 * home's `.fact/`, shown read-only. The header edits `.fact/project.yaml` on GitHub (AI edit comes with the planner);
 * each section's pencil shows its file on GitHub at the section's lines. Sections: General, Repositories, Workflows,
 * Runner pool, Experiments (when there are some), and last the Danger zone (pause and resume).
 */
export function SettingsPage({ project }: { project: string }) {
  const detail = useQuery(projectQuery(project));
  return (
    <Page
      title="Settings"
      width="narrow"
      actions={detail.data && <SettingsActions project={detail.data} />}
    >
      {detail.isPending && <Loading label="Loading settings…" />}
      {detail.isError && (
        <ErrorState message="Could not load the project." onRetry={() => void detail.refetch()} />
      )}
      {detail.data && (
        <>
          {!detail.data.settings && (
            <ErrorState
              message={`Could not read ${PROJECT_FILE}: ${detail.data.settings_error ?? "unknown error"}`}
            />
          )}
          <GeneralSection project={detail.data} controls={<SyncLabels project={project} />} />
          <RepositoriesSection project={detail.data} controls={<CheckAccess project={project} />} />
          <WorkflowsSection project={detail.data} />
          <RunnerPoolSection project={detail.data} />
          <ExperimentsSection project={detail.data} />
          <DangerZone project={detail.data} />
        </>
      )}
    </Page>
  );
}
