import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";

import { api, type Schemas } from "@/api/client";
import { repositoryConfirmationsQuery } from "@/api/queries";
import { Icon } from "@/components/icons";
import { Section } from "@/components/settings/fields";
import { ErrorState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipTarget } from "@/components/ui/tooltip";
import { detailOf } from "@/lib/api-errors";

// The repositories a project's config names that no admin of them has confirmed yet (docs/spec/19-cloud.md, A
// repository is confirmed once): no run gets a token for one until a project admin who is admin on it on GitHub
// confirms it here. Confirm is on only for such a person, as GitHub says now; anyone else sees why it is off.

type Waiting = Schemas["WaitingRepository"];

function ConfirmButton({ project, repo }: { project: string; repo: Waiting }) {
  const queryClient = useQueryClient();
  const [owner = "", name = ""] = repo.full_name.split("/");
  const confirm = useMutation({
    mutationFn: async () => {
      const { data, error } = await api.POST(
        "/api/v1/projects/{project}/repositories/{owner}/{name}/confirm",
        { params: { path: { project, owner, name } } },
      );
      if (error) {
        throw new Error(detailOf(error, "the API refused"));
      }
      return data;
    },
    onSuccess: () => queryClient.invalidateQueries(repositoryConfirmationsQuery(project)),
  });
  const button = (
    <Button
      variant="secondary"
      size="sm"
      writes
      disabled={!repo.can_confirm}
      pending={confirm.isPending}
      onClick={() => {
        confirm.mutate();
      }}
    >
      <Icon name="confirm" />
      Confirm
    </Button>
  );
  return (
    <div className="flex flex-col items-start gap-2 sm:items-end">
      {repo.can_confirm ? (
        button
      ) : (
        <Tooltip content={repo.reason}>
          <TooltipTarget>{button}</TooltipTarget>
        </Tooltip>
      )}
      {confirm.isError && <ErrorState message={`Could not confirm it: ${confirm.error.message}`} />}
    </div>
  );
}

export function RepositoryConfirmations({ project }: { project: string }) {
  const confirmations = useQuery(repositoryConfirmationsQuery(project));
  if (confirmations.isPending) {
    return null; // nothing to say until GitHub answered: most projects have nothing waiting
  }
  if (confirmations.isError) {
    return (
      <ErrorState
        message="Could not read the repositories waiting for confirmation."
        onRetry={() => void confirmations.refetch()}
      />
    );
  }
  if (confirmations.data.waiting.length === 0) {
    return null;
  }
  return (
    <Section title="Repositories to confirm">
      <p className="text-sm text-muted-foreground">
        The project&apos;s config names these repositories, and no run gets a token for one until a
        project admin who is admin on it on GitHub confirms it.
      </p>
      <ul className="flex flex-col divide-y divide-border">
        {confirmations.data.waiting.map((repo) => (
          <li
            key={repo.full_name}
            aria-label={repo.full_name}
            className="flex flex-col gap-2 py-3 sm:flex-row sm:items-start sm:justify-between"
          >
            <div className="flex flex-col gap-1">
              <code className="text-sm">{repo.full_name}</code>
              <p className="text-sm text-muted-foreground">
                Waits for a project admin who is admin on <code>{repo.full_name}</code> on GitHub.
              </p>
              {!repo.can_confirm && repo.reason && <p className="text-xs">{repo.reason}</p>}
            </div>
            <ConfirmButton project={project} repo={repo} />
          </li>
        ))}
      </ul>
    </Section>
  );
}
