import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api, type Schemas } from "@/api/client";
import { answered } from "@/api/refusal";
import { repositoryConfirmationsQuery } from "@/api/queries";
import { Icon } from "@/components/icons";
import { ActionError } from "@/components/ui/action-error";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipTarget } from "@/components/ui/tooltip";

// A repository the project's config names that no admin of it has confirmed yet (docs/spec/project-isolation.md, A
// repository is confirmed once): no run gets a token for one until a project admin who is admin on it on GitHub
// confirms it here. Confirm is on only for such a person, as GitHub says now; anyone else sees why it is off.

type Waiting = Schemas["WaitingRepository"];

function ConfirmButton({ project, repo }: { project: string; repo: Waiting }) {
  const queryClient = useQueryClient();
  const [owner = "", name = ""] = repo.full_name.split("/");
  const confirm = useMutation({
    mutationFn: () =>
      answered(
        api.POST("/api/v1/projects/{project}/repositories/{owner}/{name}/confirm", {
          params: { path: { project, owner, name } },
        }),
      ),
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
      <ActionError error={confirm.error} what="confirm it" />
    </div>
  );
}

/** What a repository waiting for its confirmation shows: whom it waits for, and Confirm. */
export function ConfirmRepository({ project, repo }: { project: string; repo: Waiting }) {
  return (
    <div className="flex flex-col gap-2 sm:flex-row sm:items-start sm:justify-between sm:gap-4">
      <div className="flex flex-col gap-1">
        <p className="reading text-sm">
          No run gets a token for this repository until a project admin who is admin on{" "}
          <code>{repo.full_name}</code> on GitHub confirms it.
        </p>
        {!repo.can_confirm && repo.reason && (
          <p className="text-xs text-muted-foreground">{repo.reason}</p>
        )}
      </div>
      <ConfirmButton project={project} repo={repo} />
    </div>
  );
}
