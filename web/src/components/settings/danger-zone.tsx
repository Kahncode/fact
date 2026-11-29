import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId } from "react";

import { api, type Schemas } from "@/api/client";
import { ErrorState } from "@/components/states";
import { Button } from "@/components/ui/button";
import { detailOf } from "@/lib/api-errors";

// The end of a project's settings, like GitHub's danger zone: what stops the factory working on the project.

function usePause(project: string) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (pause: boolean) => {
      const params = { path: { name: project } };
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
}

function PauseRow({ project }: { project: Schemas["ProjectOut"] }) {
  const toggle = usePause(project.name);
  const paused = project.paused;
  return (
    <div className="flex flex-col gap-2">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex min-w-0 flex-col gap-0.5">
          <span className="font-medium">
            {paused ? "This project is paused" : "Pause this project"}
          </span>
          <span className="text-sm text-muted-foreground">
            While paused, the scheduler starts none of its tasks; runs going on continue, and Run
            now still starts a run.
          </span>
        </div>
        <Button
          variant="outline"
          disabled={toggle.isPending}
          onClick={() => {
            toggle.mutate(!paused);
          }}
          className="border-status-failed/60 text-status-failed hover:bg-status-failed hover:text-white"
        >
          {paused ? "Resume project" : "Pause project"}
        </Button>
      </div>
      {toggle.isError && <ErrorState message={`Could not change it: ${toggle.error.message}`} />}
    </div>
  );
}

export function DangerZone({ project }: { project: Schemas["ProjectOut"] }) {
  const id = useId();
  return (
    <section aria-labelledby={id} className="flex flex-col gap-3">
      <h2 id={id} className="text-xl text-status-failed">
        Danger zone
      </h2>
      <div className="flex flex-col gap-4 rounded-md border border-status-failed/60 bg-card px-4 py-4">
        <PauseRow project={project} />
      </div>
    </section>
  );
}
