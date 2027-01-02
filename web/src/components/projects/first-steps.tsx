import { Icon } from "@/components/icons";
import { Step } from "@/components/runners/setup-parts";
import { Button } from "@/components/ui/button";
import { installUrlFrom, useHere } from "@/lib/github-install";

// Before the first project, while fact reaches no repository the person is an admin of (docs/spec/ui-home.md, Before
// the first project): the four steps to a working project, the first one open. The install link carries this page in GitHub's `state`, so
// GitHub's return to `/github/installed` brings the person back here (lib/github-install.ts), and the list is read
// again as they arrive and whenever the page gets the focus.

export function FirstSteps({ installUrl }: { installUrl: string | null | undefined }) {
  const here = useHere();
  return (
    <ol aria-label="Steps to your first project" className="flex flex-col gap-4">
      <Step n={1} title="Give fact access to a repository">
        <p className="text-sm text-muted-foreground">
          Install the GitHub App on one you are an admin of. You come back here after.
        </p>
        {installUrl && (
          <Button className="self-start" asChild>
            <a href={installUrlFrom(installUrl, here)}>
              Install the GitHub App
              <Icon name="external" />
            </a>
          </Button>
        )}
      </Step>
      <Step n={2}>
        <p className="text-muted-foreground">Pick it and name the project</p>
      </Step>
      <Step n={3}>
        <p className="text-muted-foreground">
          Connect a runner for the project's tasks: your computer or a cloud server
        </p>
      </Step>
      <Step n={4}>
        <p className="text-muted-foreground">Merge the setup PR</p>
      </Step>
    </ol>
  );
}
