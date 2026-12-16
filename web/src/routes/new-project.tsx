import { useQuery } from "@tanstack/react-query";

import { projectsQuery } from "@/api/queries";
import { Page } from "@/components/page";
import { DeletedNotice } from "@/components/projects/deleted-notice";
import { NewProject } from "@/components/projects/new-project";
import { noProjectYet } from "@/lib/factory";

/**
 * `/new/project`: create a project, which starts its onboarding, then open its onboarding view (`onRegistered`).
 * Before there is a project of your own the home opens here, so the page then says what a project is.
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
  return (
    <Page title={first ? "Start your first project" : "New project"} width="narrow">
      {deleted !== undefined && <DeletedNotice project={deleted} onDismiss={onDismiss} />}
      {first && (
        <p className="reading text-muted-foreground">
          A project is a GitHub repository fact works on: it reads its issues as tasks and opens
          pull requests for them.
        </p>
      )}
      <NewProject onRegistered={onRegistered} />
    </Page>
  );
}
