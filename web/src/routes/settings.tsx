import { usePrefetchQuery, useQuery } from "@tanstack/react-query";

import { projectQuery, projectWorkflowsQuery, sessionQuery } from "@/api/queries";
import { OpenPools } from "@/components/admin/open-pools";
import { Page } from "@/components/page";
import { DangerZone } from "@/components/settings/danger-zone";
import { PROJECT_FILE, SettingsActions } from "@/components/settings/edit-on-github";
import {
  BudgetSection,
  ExperimentsSection,
  GeneralSection,
  RepositoriesSection,
  RunnerPoolsSection,
} from "@/components/settings/project-section";
import { RepositoryConfirmations } from "@/components/settings/repository-confirmations";
import { RunnersSection } from "@/components/runners/runners-section";
import { RepositorySetupSections } from "@/components/settings/repository-setup";
import { WorkflowsSection } from "@/components/settings/workflows-section";
import { ErrorState, LiveQuery } from "@/components/states";
import { isFactory } from "@/lib/factory";

/** What the factory project's Settings cannot change, and for a factory admin the way to its runners. */
function FactoryNote() {
  const admin = useQuery({ ...sessionQuery, retry: false }).data?.factory_admin === true;
  return (
    <div className="flex flex-col items-start gap-3">
      <p className="text-sm text-muted-foreground">
        The factory project ships with fact: its config changes only with an upgrade, and its runner
        pools are the factory setting <code>pools</code>.
        {admin && " Connect and pause its runners in Admin, Pools."}
      </p>
      {admin && <OpenPools />}
    </div>
  );
}

/**
 * A project's Settings tab (docs/spec/ui-settings.md, Project settings): its config is code in its
 * home's `.fact/`, shown read-only. The header edits `.fact/project.yaml` on GitHub or opens AI edit (an admin's);
 * each section's pencil shows its file on GitHub at the section's lines. Sections: General, Repositories, Repositories
 * to confirm (only while one waits), Repository setup (one per repository, advice only), Workflows, Runners (its
 * admins', `RunnersSection`; the factory project's Runner pools instead), Experiments (when there are some), and last the
 * Danger zone (pause and resume, delete); once deleted, `onDeleted` leaves the project's pages.
 *
 * The factory project's config ships with fact (`factory/.fact/`), so its tab only shows it: no edit action, no
 * repository setup and no Danger zone. Its runners are in Admin's Pools, which a factory admin opens from here.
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
            {factory && <FactoryNote />}
            <GeneralSection project={loaded} />
            <RepositoriesSection project={loaded} />
            {!factory && <RepositoryConfirmations project={project} />}
            {!factory && <RepositorySetupSections project={project} />}
            <WorkflowsSection project={loaded} />
            {factory ? (
              <RunnerPoolsSection project={loaded} />
            ) : (
              <RunnersSection project={loaded} />
            )}
            <BudgetSection project={loaded} />
            <ExperimentsSection project={loaded} />
            {!factory && <DangerZone project={loaded} onDeleted={onDeleted} />}
          </>
        )}
      </LiveQuery>
    </Page>
  );
}
