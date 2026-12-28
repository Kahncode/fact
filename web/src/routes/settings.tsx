import { usePrefetchQuery, useQuery } from "@tanstack/react-query";

import { projectQuery, projectWorkflowsQuery } from "@/api/queries";
import { Page } from "@/components/page";
import { BudgetSection } from "@/components/settings/budget-section";
import { DangerZone } from "@/components/settings/danger-zone";
import {
  PROJECT_FILE,
  SettingsActions,
  SettingsAreCode,
} from "@/components/settings/edit-on-github";
import { RunnersSection } from "@/components/runners/runners-section";
import { RepositoriesSection } from "@/components/settings/repositories-section";
import { WorkflowsSection } from "@/components/settings/workflows-section";
import { ErrorState, LiveQuery } from "@/components/states";

/**
 * A project's Settings tab (docs/spec/ui-settings.md, Project settings): what an admin operates here, and a short
 * read-only look at the config, which is code in its home's `.fact/`. The header says so, edits `.fact/project.yaml` on
 * GitHub or opens AI edit. Sections: Runners, Repositories (what each needs on GitHub, or its confirmation), Daily
 * budget, Workflows, and last the Danger zone (pause and resume, visibility, delete); once deleted, `onDeleted` leaves
 * the project's pages.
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
      subtitle={detail.data && <SettingsAreCode project={detail.data} />}
      width="narrow"
      actions={detail.data && <SettingsActions project={detail.data} />}
    >
      <LiveQuery
        query={detail}
        source="GitHub"
        size="page"
        loading="Loading the settings…"
        failed="Could not load the settings"
      >
        {(loaded, { note }) => (
          <>
            {note}
            {!loaded.settings && (
              <ErrorState
                message={`Could not read ${PROJECT_FILE}: ${loaded.settings_error ?? "unknown error"}`}
              />
            )}
            <RunnersSection project={loaded} />
            <RepositoriesSection project={loaded} />
            <BudgetSection project={loaded} />
            <WorkflowsSection project={loaded} />
            <DangerZone project={loaded} onDeleted={onDeleted} />
          </>
        )}
      </LiveQuery>
    </Page>
  );
}
