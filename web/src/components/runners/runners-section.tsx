import { useQuery } from "@tanstack/react-query";
import { useLocation } from "@tanstack/react-router";
import { useEffect } from "react";

import type { Schemas } from "@/api/client";
import { projectPoolsQuery } from "@/api/pool-queries";
import { projectProblemsQuery } from "@/api/queries";
import { FixWithAi } from "@/components/needs-you/fix-with-ai";
import { PoolCard } from "@/components/runners/pool-card";
import { PROJECT_FILE, ViewOnGitHub } from "@/components/settings/edit-on-github";
import { Empty, ErrorState, Loading } from "@/components/states";
import { Section } from "@/components/ui/heading";
import { useAllowed } from "@/lib/access";
import { spanOf } from "@/lib/github";
import { RUNNERS_ANCHOR } from "@/lib/runners";

// Settings' Runners section (docs/spec/ui-settings.md, Runners): one card per pool the project declares,
// for its admins only (members, viewers and the public view never see it; `@/lib/access`). The pools are declared in
// `.fact/project.yaml`, whose lines its pencil opens; the machines are connected from here. While that file does not
// read, no pool is known: the section says so and leads to Fix with AI, which needs no runner of the project's.

/** No pool to connect a runner to, as fact cannot read the file that declares them: what fixes it. */
function NoPools({ project }: { project: string }) {
  const problems = useQuery(projectProblemsQuery(project)).data;
  const refused = problems?.find((problem) => problem.case === "config_refused");
  return (
    <Empty title="No runner pool yet" sketch="factory" size="section">
      <div className="flex flex-col items-center gap-3">
        <span>
          fact cannot read <code>{PROJECT_FILE}</code>, which declares the pools. Once it is fixed,
          connect a runner here.
        </span>
        {refused?.refusal && (
          <FixWithAi project={project} fix={{ refusal: refused.refusal, error: refused.detail }} />
        )}
      </div>
    </Empty>
  );
}

export function RunnersSection({ project }: { project: Schemas["ProjectDetail"] }) {
  const { admin } = useAllowed();
  const pools = useQuery({ ...projectPoolsQuery(project.name), enabled: admin });
  const hash = useLocation({ select: (location) => location.hash });
  const loaded = pools.isSuccess;
  // the section renders once the project has loaded, after the router looked for the anchor: scroll to it then
  useEffect(() => {
    if (loaded && hash === RUNNERS_ANCHOR) {
      document.getElementById(RUNNERS_ANCHOR)?.scrollIntoView({ block: "start" });
    }
  }, [loaded, hash]);
  if (!admin) return null;
  const lines = spanOf([project.settings_lines?.pools]);
  return (
    <Section
      id={RUNNERS_ANCHOR}
      title="Runners"
      actions={<ViewOnGitHub project={project} path={PROJECT_FILE} lines={lines} />}
    >
      <p className="text-sm text-muted-foreground">
        The machines that run this project&apos;s tasks. Declared in <code>{PROJECT_FILE}</code>;
        connected from here.
        {(pools.data?.length ?? 0) > 1 &&
          " A run goes to the pool of highest priority that can take it."}
      </p>
      {pools.isPending && <Loading label="Loading the runners…" />}
      {pools.isError && (
        <ErrorState
          message="Could not load the runners"
          error={pools.error}
          onRetry={() => void pools.refetch()}
        />
      )}
      {pools.data?.length === 0 && <NoPools project={project.name} />}
      {pools.data?.map((pool) => (
        <PoolCard key={pool.name} project={project.name} pool={pool} quiet={project.quiet} />
      ))}
    </Section>
  );
}
