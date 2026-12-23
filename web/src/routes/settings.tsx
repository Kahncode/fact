import { usePrefetchQuery, useQuery } from "@tanstack/react-query";

import { projectQuery, projectWorkflowsQuery } from "@/api/queries";
import { Page } from "@/components/page";
import { DangerZone } from "@/components/settings/danger-zone";
import { PROJECT_FILE, SettingsActions } from "@/components/settings/edit-on-github";
import {
  BudgetSection,
  ExperimentsSection,
  GeneralSection,
  RepositoriesSection,
} from "@/components/settings/project-section";
import { RepositoryConfirmations } from "@/components/settings/repository-confirmations";
import { RunnersSection } from "@/components/runners/runners-section";
import { RepositorySetupSections } from "@/components/settings/repository-setup";
import { WorkflowsSection } from "@/components/settings/workflows-section";
import { ErrorState, LiveQuery } from "@/components/states";

/**
 * A project's Settings tab (docs/spec/ui-settings.md, Project settings): its config is code in its
 * home's `.fact/`, shown read-only. The header edits `.fact/project.yaml` on GitHub or opens AI edit (an admin's);
 * each section's pencil shows its file on GitHub at the section's lines. Sections: General, Repositories, Repositories
 * to confirm (only while one waits), Repository setup (one per repository, advice only), Workflows, Runners (its
 * admins', `RunnersSection`), Experiments (when there are some), and last the
 * Danger zone (pause and resume, delete); once deleted, `onDeleted` leaves the project's pages.
 */
export function SettingsPage({
  project,
  onDeleted,
}: {
  project: string;
  onDeleted: (project: string) => void;
}) {
  const detail = useQuery(projectQuery(project));
  // Both read the home's `.fact/` (on GitHub for a project without a checkout): ask for the workflows at once rather
  // than once the project is loaded and its Workflows section renders.
  usePrefetchQuery(projectWorkflowsQuery(project));
  return (
    <Page
      title="Settings"
      width="narrow"
      actions={detail.data && <SettingsActions project={detail.data} />}
    >
      <LiveQuery
        query={detail}
        source="GitHub"
        size="page"
        loading="Loading the settings…"
        failed="Could not load the settings."
      >
        {(loaded, { note }) => (
          <>
            {note}
            {!loaded.settings && (
              <ErrorState
                message={`Could not read ${PROJECT_FILE}: ${loaded.settings_error ?? "unknown error"}`}
              />
            )}
            <GeneralSection project={loaded} />
            <RepositoriesSection project={loaded} />
            <RepositoryConfirmations project={project} />
            <RepositorySetupSections project={project} />
            <WorkflowsSection project={loaded} />
            <RunnersSection project={loaded} />
            <BudgetSection project={loaded} />
            <ExperimentsSection project={loaded} />
            <DangerZone project={loaded} onDeleted={onDeleted} />
          </>
        )}
      </LiveQuery>
    </Page>
  );
}
