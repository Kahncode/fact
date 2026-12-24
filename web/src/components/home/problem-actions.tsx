import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import { api } from "@/api/client";
import { refusal } from "@/api/refusal";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { RUNNERS_ANCHOR } from "@/lib/runners";

// The actions of a project problem (docs/spec/project-problems.md, Project problems), an admin's, shared by its
// banner and its Inbox item's card.

/** What a Resume resumes: the project, or its pool paused by fact (a machine not set up), its usage reserve or a person. */
export type Paused = "project_paused" | "pool_misconfigured" | "pool_reserve" | "pool_paused";

function useResume(project: string, paused: Paused, pool: string | null | undefined) {
  const client = useQueryClient();
  return useMutation({
    mutationFn: async () => {
      const key = pool ?? "";
      const owner = key.slice(0, key.lastIndexOf("/"));
      const name = key.slice(key.lastIndexOf("/") + 1);
      const { error, response } =
        paused === "project_paused"
          ? await api.POST("/api/v1/projects/{project}/resume", {
              params: { path: { project } },
            })
          : await api.DELETE("/api/v1/pools/{project}/{pool}/pause", {
              params: { path: { project: owner, pool: name } },
            });
      if (error) throw refusal(error, response);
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

/** Lift the project's daily budget hold for the rest of the UTC day: its held runs and tasks go on. */
export function LiftBudget({ project }: { project: string }) {
  const client = useQueryClient();
  const lift = useMutation({
    mutationFn: async () => {
      const { error, response } = await api.POST("/api/v1/projects/{project}/budget/lift", {
        params: { path: { project } },
      });
      if (error) throw refusal(error, response);
    },
    onSettled: () =>
      Promise.all([
        client.invalidateQueries({ queryKey: ["projects"] }),
        client.invalidateQueries({ queryKey: ["notifications"] }),
      ]),
  });
  return (
    <Button
      size="sm"
      variant="secondary"
      pending={lift.isPending}
      title={lift.isError ? `Could not lift it: ${lift.error.message}` : undefined}
      onClick={() => {
        lift.mutate();
      }}
    >
      <Icon name="start" />
      Lift for today
    </Button>
  );
}

/** Open the project's Settings at its Runners section, where its runner pool is. */
export function ToSettings({ project, children }: { project: string; children: string }) {
  return (
    <Button size="sm" variant="secondary" asChild>
      <Link to="/projects/$project/settings" params={{ project }} hash={RUNNERS_ANCHOR}>
        <Icon name="settings" />
        {children}
      </Link>
    </Button>
  );
}
