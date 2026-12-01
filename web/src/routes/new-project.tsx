import { Page } from "@/components/page";
import { NewProject } from "@/components/projects/new-project";

/** `/new/project`: create a project, which starts its onboarding, then open its onboarding view (`onRegistered`). */
export function NewProjectPage({
  onRegistered,
}: {
  onRegistered: (name: string) => void | Promise<void>;
}) {
  return (
    <Page title="New project" width="narrow">
      <NewProject onRegistered={onRegistered} />
    </Page>
  );
}
