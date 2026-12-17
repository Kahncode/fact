import { useQuery } from "@tanstack/react-query";
import { useId } from "react";

import { projectPoolsQuery } from "@/api/pool-queries";
import { projectWorkflowsQuery } from "@/api/queries";
import { PoolCard } from "@/components/runners/pool-card";
import { ErrorState, Loading } from "@/components/states";
import { Section } from "@/components/ui/heading";
import { FACTORY_PROJECT } from "@/lib/factory";

// Admin's Pools (docs/spec/ui-settings.md, Admin; Runners): the factory project's own pools, which run
// onboarding and the factory's other work, in the cards of Settings' Runners section (Pause, Resume, Remove, Connect a
// runner). The factory project has no Settings to hold them: its `.fact/` ships with fact.

export function AdminPools() {
  const id = useId();
  const pools = useQuery(projectPoolsQuery(FACTORY_PROJECT));
  const workflows = useQuery(projectWorkflowsQuery(FACTORY_PROJECT));
  return (
    <Section id={id} title="Pools">
      <p className="text-sm text-muted-foreground">
        The factory&apos;s own pools: they run onboarding and the factory&apos;s other work. No
        project runs on them. Declared under <code>pools</code> in <code>fact.yaml</code>, or{" "}
        <code>fact.production.yaml</code> for the hosted factory; connected from here.
      </p>
      {pools.isPending && <Loading label="Loading the pools…" />}
      {pools.isError && (
        <ErrorState message="Could not load the pools." onRetry={() => void pools.refetch()} />
      )}
      {pools.data?.map((pool) => (
        <PoolCard
          key={pool.name}
          project={FACTORY_PROJECT}
          pool={pool}
          secrets={workflows.data?.secrets ?? []}
        />
      ))}
    </Section>
  );
}
