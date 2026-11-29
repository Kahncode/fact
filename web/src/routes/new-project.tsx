import { Page } from "@/components/page";
import { NewProject } from "@/components/projects/new-project";

/** `/projects/new`: onboard a project, then go to its Home (`onRegistered`). */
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
