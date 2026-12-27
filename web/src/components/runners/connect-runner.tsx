import { useQuery } from "@tanstack/react-query";
import { useId, useState } from "react";

import { projectPoolsQuery } from "@/api/pool-queries";
import { versionQuery } from "@/api/queries";
import { HostedSteps } from "@/components/runners/hosted-steps";
import { LocalSteps } from "@/components/runners/local-steps";
import { useConnectToken, type ReplacedToken } from "@/components/runners/use-connect-token";
import { Loading } from "@/components/states";
import { CloseButton } from "@/components/ui/close-button";
import { Heading } from "@/components/ui/heading";
import { Surface } from "@/components/ui/surface";
import { nextRunnerName, poolName, type Runner, type RunType } from "@/lib/runners";

// Connect a runner (docs/spec/ui-settings.md, Connect a runner): one panel, the same in Settings and in
// onboarding (which has no Close), that takes the person to a connected runner. The API says whether the factory is a
// local one, which decides the steps (`hosted-steps.tsx`, `local-steps.tsx`): each has the command with a new pool token
// (made when the panel opens, shown once), then Waiting for your runner, which turns into Connected once the runner's
// first heartbeat comes down the stream (the pools read refetches on the project's hint, `@/api/pool-queries`).

/** What the steps of either factory show. */
export interface ConnectSteps {
  /** `<project>/<pool>`. */
  poolKey: string;
  runType: RunType;
  /** The token takes the place of one made before. */
  replacing: boolean;
  token: ReturnType<typeof useConnectToken>;
  firstName: string;
  /** The runner the token connected, once it did. */
  runner: Runner | undefined;
}

export function ConnectRunner({
  project,
  pool,
  runType = "docker",
  replaces,
  onClose,
}: {
  project: string;
  /** The pool's own name, such as `default`. */
  pool: string;
  /** `local`: known already (a runner set up again), so the command says it; else the terminal asks. */
  runType?: RunType;
  /** The token this one takes the place of: a runner's row opened it. */
  replaces?: ReplacedToken | undefined;
  /** Settings' Close; onboarding has none. */
  onClose?: () => void;
}) {
  const key = `${project}/${pool}`;
  const titleId = useId();
  const pools = useQuery(projectPoolsQuery(project));
  const version = useQuery(versionQuery);
  const [firstName] = useState(
    () => replaces?.name ?? nextRunnerName(pools.data?.find((p) => p.name === key)),
  );
  const token = useConnectToken(project, pool, firstName, replaces);
  const record = token.created?.record;
  const runner = pools.data
    ?.find((p) => p.name === key)
    ?.connections?.find((each) => each.token_id === record?.id);

  const steps: ConnectSteps = {
    poolKey: key,
    runType,
    replacing: replaces !== undefined,
    token,
    firstName,
    runner,
  };

  return (
    <Surface aria-labelledby={titleId} role="region" className="flex flex-col gap-4">
      <div className="flex items-start justify-between gap-3">
        <Heading level="section" id={titleId}>
          Connect a runner to{" "}
          <span className="font-mono text-base">
            {project} / {poolName(key)}
          </span>
        </Heading>
        {onClose && <CloseButton label="Close" onClick={onClose} />}
      </div>
      {version.isPending ? (
        <Loading label="Loading the steps…" />
      ) : (
        <ol className="flex flex-col gap-5">
          {version.data?.local_factory ? (
            <LocalSteps {...steps} />
          ) : (
            <HostedSteps {...steps} factorySha={version.data?.factory_sha} />
          )}
        </ol>
      )}
    </Surface>
  );
}
