import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api } from "@/api/client";
import { answered } from "@/api/refusal";
import { repositorySetupQuery } from "@/api/queries";
import { Icon } from "@/components/icons";
import { ActionError } from "@/components/ui/action-error";
import { Button } from "@/components/ui/button";

/** Writes fact's labels on the task repository: the one thing of a repository's setup fact changes itself. */
export function SyncLabels({ project }: { project: string }) {
  const queryClient = useQueryClient();
  const sync = useMutation({
    mutationFn: () =>
      answered(
        api.POST("/api/v1/projects/{project}/labels/sync", {
          params: { path: { project } },
        }),
      ),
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
      <ActionError error={sync.error} what="sync the labels" />
    </div>
  );
}
