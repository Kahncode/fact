import { Step } from "@/components/runners/setup-parts";
import { Button } from "@/components/ui/button";

// Before the first project, while fact reaches no repository the person is an admin of (docs/spec/ui-home.md, Before
// the first project): the four steps to a working project, the first one open. GitHub sends the person back to
// `/new/project` after the install, and the list is read again when the page gets the focus.

export function FirstSteps({ installUrl }: { installUrl: string | null | undefined }) {
  return (
    <ol aria-label="Steps to your first project" className="flex flex-col gap-4">
      <Step n={1} title="Give fact access to a repository">
        <p className="text-sm text-muted-foreground">
          Install the GitHub App on one you are an admin of. You come back here after.
        </p>
        {installUrl && (
          <Button className="self-start" asChild>
            <a href={installUrl}>Install the GitHub App</a>
          </Button>
        )}
      </Step>
      <Step n={2}>
        <p className="text-muted-foreground">Pick it and name the project</p>
      </Step>
      <Step n={3}>
        <p className="text-muted-foreground">
          Connect a runner for its tasks: your computer or a cloud server
        </p>
      </Step>
      <Step n={4}>
        <p className="text-muted-foreground">Merge the setup PR</p>
      </Step>
    </ol>
  );
}
