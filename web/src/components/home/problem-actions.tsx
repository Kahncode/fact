import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import { api } from "@/api/client";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { detailOf } from "@/lib/api-errors";

// The actions of a project problem (docs/spec/11-ui-and-notifications.md, Project problems), an admin's, shared by its
// banner and its Inbox item's card.

/** What a Resume resumes: the project, or its pool paused by its usage reserve or by a person. */
export type Paused = "project_paused" | "pool_reserve" | "pool_paused";

function useResume(project: string, paused: Paused, pool: string | null | undefined) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const key = pool ?? "";
      const owner = key.slice(0, key.lastIndexOf("/"));
      const name = key.slice(key.lastIndexOf("/") + 1);
      const { error } =
        paused === "project_paused"
          ? await api.POST("/api/v1/projects/{project}/resume", {
              params: { path: { project } },
            })
          : await api.DELETE("/api/v1/pools/{project}/{pool}/pause", {
              params: { path: { project: owner, pool: name } },
            });
      if (error) throw new Error(detailOf(error, "the API refused"));
    },
    onSettled: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: ["projects"] }),
        client.invalidateQueries({ queryKey: ["notifications"] }),
      ]),
  });
}

/** Resume the paused project, or its paused pool (keyed `<project>/<pool>`). */
export function Resume({
  project,
  paused,
  pool,
}: {
  project: string;
  paused: Paused;
  pool?: string | null | undefined;
}) {
  const resume = useResume(project, paused, pool);
  return (
    <Button
      size="sm"
      variant="secondary"
      pending={resume.isPending}
      title={resume.isError ? `Could not resume: ${resume.error.message}` : undefined}
      onClick={() => {
        resume.mutate();
      }}
    >
      <Icon name="start" />
      Resume
    </Button>
  );
}

/** Open the project's Settings, where its runner pool is. */
export function ToSettings({ project, children }: { project: string; children: string }) {
  return (
    <Button size="sm" variant="secondary" asChild>
      <Link to="/projects/$project/settings" params={{ project }}>
        <Icon name="settings" />
        {children}
      </Link>
    </Button>
  );
}
