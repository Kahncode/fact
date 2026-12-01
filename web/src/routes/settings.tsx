import { usePrefetchQuery, useQuery } from "@tanstack/react-query";

import { projectQuery, projectWorkflowsQuery } from "@/api/queries";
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
import { ErrorState, LiveQuery } from "@/components/states";
import { isFactory } from "@/lib/factory";

/**
 * A project's Settings tab (docs/spec/11-ui-and-notifications.md, Project settings): its config is code in its
 * home's `.fact/`, shown read-only. The header edits `.fact/project.yaml` on GitHub (AI edit comes with the planner);
 * each section's pencil shows its file on GitHub at the section's lines. Sections: General, Repositories, Workflows,
 * Runner pool, Experiments (when there are some), and last the Danger zone (pause and resume, delete); once deleted,
 * `onDeleted` leaves the project's pages.
 *
 * The factory project's config ships with fact (`factory/.fact/`), so its tab only shows it: no edit action, no
 * GitHub checks and no Danger zone.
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
  const factory = isFactory(project);
  return (
    <Page
      title="Settings"
      width="narrow"
      actions={detail.data && !factory && <SettingsActions project={detail.data} />}
    >
      <LiveQuery
        query={detail}
        source="GitHub"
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
            {factory && (
              <p className="text-sm text-muted-foreground">
                The factory project ships with fact: its config changes only with an upgrade, and
                its runner pool is the factory setting <code>factory.runner_pool</code>.
              </p>
            )}
            <GeneralSection
              project={loaded}
              controls={!factory && <SyncLabels project={project} />}
            />
            <RepositoriesSection
              project={loaded}
              controls={!factory && <CheckAccess project={project} />}
            />
            <WorkflowsSection project={loaded} />
            <RunnerPoolSection project={loaded} />
            <ExperimentsSection project={loaded} />
            {!factory && <DangerZone project={loaded} onDeleted={onDeleted} />}
          </>
        )}
      </LiveQuery>
    </Page>
  );
}
