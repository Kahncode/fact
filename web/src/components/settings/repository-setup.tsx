import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api } from "@/api/client";
import { repositorySetupQuery } from "@/api/queries";
import { Icon } from "@/components/icons";
import { SetupChecklist } from "@/components/repository-setup/setup-checklist";
import { Section } from "@/components/settings/fields";
import { ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { detailOf } from "@/lib/api-errors";
import type { RepositorySetup } from "@/lib/repository-setup";

// The Settings tab's Repository setup sections (docs/spec/12-integrations.md, Repository setup): one per repository,
// the home first, each check with its status, message and GitHub link. Advice only: fact changes no repository
// setting; the one thing it writes is its labels, with Sync labels on the task repository's labels row.

function SyncLabels({ project }: { project: string }) {
  const queryClient = useQueryClient();
  const sync = useMutation({
    mutationFn: async () => {
      const { data, error } = await api.POST("/api/v1/projects/{project}/labels/sync", {
        params: { path: { project } },
      });
      if (error) {
        throw new Error(detailOf(error, "the API refused"));
      }
      return data;
    },
    onSuccess: () => queryClient.invalidateQueries(repositorySetupQuery(project)),
  });
  return (
    <div className="flex flex-col items-start gap-2 sm:items-end">
      <Button
        variant="secondary"
        size="sm"
        writes
        pending={sync.isPending}
        onClick={() => {
          sync.mutate();
        }}
      >
        <Icon name="sync" />
        Sync labels
      </Button>
      {sync.data && (
        <p role="status" className="text-xs">
          {sync.data.changed} of {sync.data.labels.length} labels changed
        </p>
      )}
      {sync.isError && <ErrorState message={`Could not sync the labels: ${sync.error.message}`} />}
    </div>
  );
}

function describe(setup: RepositorySetup): string {
  const roles = [setup.home && "home", setup.task_repository && "task repository"].filter(Boolean);
  return roles.length > 0 ? roles.join(" · ") : "repository";
}

export function RepositorySetupSections({ project }: { project: string }) {
  const setup = useQuery(repositorySetupQuery(project));
  if (setup.isPending) {
    return <Loading label="Reading the repository setup on GitHub…" />;
  }
  if (setup.isError) {
    return (
      <ErrorState
        message="Could not read the repository setup."
        onRetry={() => void setup.refetch()}
      />
    );
  }
  return (
    <>
      {setup.data.repositories.map((repo) => (
        <Section key={repo.full_name} title={`Repository setup · ${repo.full_name}`}>
          <p className="text-sm text-muted-foreground">
            <code>{repo.full_name}</code>, the project&apos;s {describe(repo)}. Advice only: fact
            changes no setting here, you do on GitHub.
          </p>
          <SetupChecklist
            setup={repo}
            labelsAction={repo.task_repository && <SyncLabels project={project} />}
          />
        </Section>
      ))}
    </>
  );
}
