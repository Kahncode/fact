import { useMutation } from "@tanstack/react-query";

import { api, type Schemas } from "@/api/client";
import { GitHubMark, Icon } from "@/components/icons";
import { ErrorState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { detailOf } from "@/lib/api-errors";
import { cn } from "@/lib/utils";

function AccessResult({ access }: { access: Schemas["GitHubAccess"] }) {
  if (access.error) {
    return <ErrorState message={access.error} />;
  }
  return (
    <ul aria-label="GitHub access" className="flex flex-col gap-1 text-sm">
      <li>
        App <code>{access.app_slug}</code> (id {access.app_id})
      </li>
      {access.repositories.map((repo) => (
        <li key={repo.full_name} className={cn(!repo.ok && "text-status-failed")}>
          <code>{repo.full_name}</code>:{" "}
          {repo.ok
            ? `reached, installation ${String(repo.installation_id)} on ${repo.account ?? "?"}`
            : repo.error}
        </li>
      ))}
    </ul>
  );
}

export function CheckAccess({ project }: { project: string }) {
  const check = useMutation({
    mutationFn: async () => {
      const { data, error } = await api.POST("/api/v1/projects/{project}/github/check", {
        params: { path: { project } },
      });
      if (error) {
        throw new Error(detailOf(error, "the API refused"));
      }
      return data;
    },
  });
  return (
    <div className="flex flex-col gap-2">
      <Button
        variant="secondary"
        className="self-start"
        pending={check.isPending}
        onClick={() => {
          check.mutate();
        }}
      >
        <GitHubMark />
        Check GitHub access
      </Button>
      {check.data && <AccessResult access={check.data} />}
      {check.isError && (
        <ErrorState message={`Could not check GitHub access: ${check.error.message}`} />
      )}
    </div>
  );
}

export function SyncLabels({ project }: { project: string }) {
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
  });
  return (
    <div className="flex flex-col gap-2">
      <Button
        variant="secondary"
        className="self-start"
        pending={sync.isPending}
        onClick={() => {
          sync.mutate();
        }}
      >
        <Icon name="sync" />
        Sync labels
      </Button>
      {sync.data && (
        <p role="status" className="text-sm">
          {sync.data.changed} of {sync.data.labels.length} labels changed on{" "}
          <code>{sync.data.repo}</code>
        </p>
      )}
      {sync.isError && <ErrorState message={`Could not sync the labels: ${sync.error.message}`} />}
    </div>
  );
}
