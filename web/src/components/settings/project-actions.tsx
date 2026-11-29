import { useMutation, useQueryClient } from "@tanstack/react-query";

import { api, type Schemas } from "@/api/client";
import { Section } from "@/components/settings/fields";
import { ErrorState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";

/** The `detail` of an API error answer (FastAPI's `{detail}`), else a fallback. */
function detailOf(error: unknown, fallback: string) {
  const detail = (error as { detail?: unknown } | undefined)?.detail;
  return typeof detail === "string" ? detail : fallback;
}

function PauseToggle({ project }: { project: Schemas["ProjectOut"] }) {
  const client = useQueryClient();
  const toggle = useMutation({
    mutationFn: async (pause: boolean) => {
      const params = { path: { name: project.name } };
      const { data, error } = pause
        ? await api.POST("/api/v1/projects/{name}/pause", { params })
        : await api.POST("/api/v1/projects/{name}/resume", { params });
      if (error) {
        throw new Error(detailOf(error, "the API refused"));
      }
      return data;
    },
    onSettled: () => client.invalidateQueries({ queryKey: ["projects"] }),
  });
  const paused = project.paused;
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center gap-3">
        <button
          type="button"
          role="switch"
          aria-checked={paused}
          aria-label="Pause project"
          disabled={toggle.isPending}
          onClick={() => {
            toggle.mutate(!paused);
          }}
          className={cn(
            "relative inline-flex h-6 w-11 shrink-0 items-center rounded-full border transition-colors disabled:opacity-50",
            paused ? "bg-status-waiting" : "bg-muted",
          )}
        >
          <span
            className={cn(
              "inline-block size-4 rounded-full bg-card shadow transition-transform",
              paused ? "translate-x-6" : "translate-x-1",
            )}
          />
        </button>
        <span className="font-medium">{paused ? "Paused" : "Running"}</span>
      </div>
      <p className="text-sm text-muted-foreground">
        A paused project starts no new runs on its own; runs already going continue, and a run
        started by hand still starts.
      </p>
      {toggle.isError && <ErrorState message={`Could not change it: ${toggle.error.message}`} />}
    </div>
  );
}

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

function CheckAccess({ project }: { project: string }) {
  const check = useMutation({
    mutationFn: async () => {
      const { data, error } = await api.POST("/api/v1/projects/{name}/github/check", {
        params: { path: { name: project } },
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
        variant="outline"
        className="self-start"
        disabled={check.isPending}
        onClick={() => {
          check.mutate();
        }}
      >
        Check GitHub access
      </Button>
      {check.data && <AccessResult access={check.data} />}
      {check.isError && <ErrorState message={`Could not check: ${check.error.message}`} />}
    </div>
  );
}

function SyncLabels({ project }: { project: string }) {
  const sync = useMutation({
    mutationFn: async () => {
      const { data, error } = await api.POST("/api/v1/projects/{name}/labels/sync", {
        params: { path: { name: project } },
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
        variant="outline"
        className="self-start"
        disabled={sync.isPending}
        onClick={() => {
          sync.mutate();
        }}
      >
        Sync labels
      </Button>
      {sync.data && (
        <p role="status" className="text-sm">
          {sync.data.changed} of {sync.data.labels.length} labels changed on{" "}
          <code>{sync.data.repo}</code>
        </p>
      )}
      {sync.isError && <ErrorState message={`Could not sync: ${sync.error.message}`} />}
    </div>
  );
}

/** Pause the project, check the GitHub App reaches its repositories, create fact's labels on its tracker. */
export function ProjectActions({ project }: { project: Schemas["ProjectOut"] }) {
  return (
    <Section title="Controls">
      <PauseToggle project={project} />
      <CheckAccess project={project.name} />
      <SyncLabels project={project.name} />
    </Section>
  );
}
