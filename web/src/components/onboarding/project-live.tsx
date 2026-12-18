import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import { projectPoolsQuery } from "@/api/pool-queries";
import { projectQuery } from "@/api/queries";
import { PageTitle } from "@/components/page";
import { ConnectRunner } from "@/components/runners/connect-runner";
import { ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { useAllowed } from "@/lib/access";

// The setup's last step, once the project is live (docs/spec/onboarding.md, The page): Connect a runner, the panel of
// Settings as it is, then the project's Home. Connect later only leaves: Home's banner offers the same panel until a
// runner connects. A member, who connects none, is told an admin does.

function ConnectIt({ project, pool }: { project: string; pool: string }) {
  const pools = useQuery(projectPoolsQuery(project));
  const connected = pools.data?.some((each) => (each.connections ?? []).some((r) => r.connected));
  return (
    <>
      <ConnectRunner project={project} pool={pool} />
      <div className="flex flex-wrap items-center gap-3">
        <Button asChild variant={connected ? "default" : "secondary"}>
          <Link to="/projects/$project" params={{ project }}>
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

export function ProjectLive({ project }: { project: string }) {
  const { admin } = useAllowed();
  const detail = useQuery(projectQuery(project));
  const settings = detail.data?.settings as { runner_pool?: string } | null | undefined;
  return (
    <>
      <PageTitle
        title={`${project} is live`}
        subtitle={
          admin
            ? "Connect a runner, and fact starts on its tasks."
            : "An admin of the project connects a runner, then fact starts on its tasks."
        }
      />
      {!admin ? (
        <Button asChild className="self-start">
          <Link to="/projects/$project" params={{ project }}>
            Open {project}
          </Link>
        </Button>
      ) : detail.isPending ? (
        <Loading label="Loading the project…" size="page" />
      ) : settings?.runner_pool ? (
        <ConnectIt project={project} pool={settings.runner_pool} />
      ) : (
        <ErrorState
          message={`Could not read ${project}'s config.`}
          onRetry={() => void detail.refetch()}
        />
      )}
    </>
  );
}
