import { useQuery } from "@tanstack/react-query";
import { useId } from "react";

import type { Schemas } from "@/api/client";
import { projectPoolsQuery } from "@/api/pool-queries";
import { projectWorkflowsQuery } from "@/api/queries";
import { PoolCard } from "@/components/runners/pool-card";
import { PROJECT_FILE, ViewOnGitHub } from "@/components/settings/edit-on-github";
import { ErrorState, Loading } from "@/components/states";
import { Section } from "@/components/ui/heading";
import { useAllowed } from "@/lib/access";
import { spanOf } from "@/lib/github";

// Settings' Runners section (docs/spec/11-ui-and-notifications.md, Runners): one card per pool the project declares,
// for its admins only (members, viewers and the public view never see it; `@/lib/access`). The pools are declared in
// `.fact/project.yaml`, whose lines its pencil opens; the machines are connected from here.

export function RunnersSection({ project }: { project: Schemas["ProjectDetail"] }) {
  const { admin } = useAllowed();
  const id = useId();
  const pools = useQuery({ ...projectPoolsQuery(project.name), enabled: admin });
  const workflows = useQuery({ ...projectWorkflowsQuery(project.name), enabled: admin });
  if (!admin) return null;
  const lines = spanOf(["pools", "runner_pool"].map((key) => project.settings_lines?.[key]));
  return (
    <Section
      id={id}
      title="Runners"
      actions={<ViewOnGitHub project={project} path={PROJECT_FILE} lines={lines} />}
    >
      <p className="text-sm text-muted-foreground">
        The machines that run this project&apos;s tasks. Declared in <code>{PROJECT_FILE}</code>;
        connected from here.
      </p>
      {pools.isPending && <Loading label="Loading the runners…" />}
      {pools.isError && (
        <ErrorState message="Could not load the runners." onRetry={() => void pools.refetch()} />
      )}
      {pools.data?.map((pool) => (
        <PoolCard
          key={pool.name}
          project={project.name}
          pool={pool}
          secrets={workflows.data?.secrets ?? []}
        />
      ))}
    </Section>
  );
}
