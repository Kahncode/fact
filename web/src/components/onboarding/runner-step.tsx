import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import { projectQuery } from "@/api/queries";
import { Icon } from "@/components/icons";
import { useRunnerConnected } from "@/components/onboarding/runner-connected";
import { ConnectRunner } from "@/components/runners/connect-runner";
import { ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { useAllowed } from "@/lib/access";

// The setup's last step, once the project is live (docs/spec/onboarding.md, The runner comes last): Connect a runner,
// the panel of Settings as it is, for the pool the project's config names, then the project's Home. Connect later only
// leaves: Home's banner offers the same panel until a runner connects. A member, who connects none, is told an admin
// does.

function ConnectIt({ project, pool }: { project: string; pool: string }) {
  const connected = useRunnerConnected(project, true);
  return (
    <>
      <ConnectRunner project={project} pool={pool} />
      <div className="flex flex-wrap items-center gap-3">
        <Button asChild variant={connected ? "default" : "secondary"}>
          <Link to="/projects/$project" params={{ project }}>
            <Icon name={connected ? "enter" : "scheduled"} />
            {connected ? `Open ${project}` : "Connect later"}
          </Link>
        </Button>
        {!connected && (
          <span className="text-sm text-muted-foreground">
            fact starts no task until a runner connects. You can connect one later in Settings.
          </span>
        )}
      </div>
    </>
  );
}

export function RunnerStep({ project }: { project: string }) {
  const { admin } = useAllowed();
  const detail = useQuery(projectQuery(project));
  const settings = detail.data?.settings as
    { pools?: { name: string; priority: number }[] } | null | undefined;
  // the pool its runs go to first; a starter declares one
  const pool = settings?.pools?.toSorted((a, b) => b.priority - a.priority)[0];
  if (!admin) {
    return (
      <>
        <p className="text-sm text-ink-muted">
          An admin of the project connects a runner, then fact starts on its tasks.
        </p>
        <Button asChild className="self-start">
          <Link to="/projects/$project" params={{ project }}>
            <Icon name="enter" />
            Open {project}
          </Link>
        </Button>
      </>
    );
  }
  if (detail.isPending) return <Loading label="Loading the project…" />;
  if (!pool) {
    return (
      <ErrorState
        message={`Could not read ${project}'s config`}
        error={detail.error}
        onRetry={() => void detail.refetch()}
      />
    );
  }
  return <ConnectIt project={project} pool={pool.name} />;
}
