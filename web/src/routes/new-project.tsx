import { useQuery } from "@tanstack/react-query";

import { projectsQuery, reachableRepositoriesQuery } from "@/api/queries";
import { Page } from "@/components/page";
import { DeletedNotice } from "@/components/projects/deleted-notice";
import { FirstSteps } from "@/components/projects/first-steps";
import { NewProject } from "@/components/projects/new-project";
import { noProjectYet } from "@/lib/factory";

/**
 * `/new/project`: create a project, which starts its onboarding, then open its onboarding view (`onRegistered`).
 * Before there is a project of your own the home opens here, so the page then says what a project is, and leads with
 * the steps to one while the GitHub App reaches no repository the person is an admin of (docs/spec/ui-home.md, Before
 * the first project). The install link carries this page in GitHub's `state`, so GitHub's
 * return to `/github/installed` brings the person back here, where the list is read again (lib/github-install.ts).
 */
export function NewProjectPage({
  deleted,
  onDismiss,
  onRegistered,
}: {
  deleted?: string | undefined;
  onDismiss: () => void;
  onRegistered: (name: string) => void | Promise<void>;
}) {
  const projects = useQuery(projectsQuery);
  const first = projects.data !== undefined && noProjectYet(projects.data);
  const reachable = useQuery(reachableRepositoriesQuery);
  const none = reachable.data && !reachable.data.error && reachable.data.repositories.length === 0;
  return (
    <Page title={first ? "Start your first project" : "New project"} width="narrow">
      {deleted !== undefined && <DeletedNotice project={deleted} onDismiss={onDismiss} />}
      {first && none ? (
        <FirstSteps installUrl={reachable.data.install_url} />
      ) : (
        <>
          {first && (
            <p className="reading text-muted-foreground">
              A project is a GitHub repository fact works on: it reads its issues as tasks and opens
              pull requests for them.
            </p>
          )}
          <NewProject onRegistered={onRegistered} />
        </>
      )}
    </Page>
  );
}
