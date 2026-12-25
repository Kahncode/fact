import { useQuery } from "@tanstack/react-query";
import { useId, useState, type ReactNode } from "react";

import { projectPoolsQuery } from "@/api/pool-queries";
import { versionQuery } from "@/api/queries";
import { PrepareServer } from "@/components/runners/prepare-server";
import { Requirements } from "@/components/runners/requirements";
import { RunnerCommand } from "@/components/runners/runner-command";
import { RunnerWaiting } from "@/components/runners/runner-waiting";
import { Code, Step } from "@/components/runners/setup-parts";
import { useConnectToken, type ReplacedToken } from "@/components/runners/use-connect-token";
import { CloseButton } from "@/components/ui/close-button";
import { Heading } from "@/components/ui/heading";
import { RadioCards } from "@/components/ui/radio-cards";
import { Surface } from "@/components/ui/surface";
import { SERVER_ACCOUNT, serverInstall, switchAccount, type Where } from "@/lib/runner-setup";
import {
  installCommand,
  joinCommand,
  nextRunnerName,
  poolName,
  thisOs,
  type MachineOs,
  type RunType,
} from "@/lib/runners";

// Connect a runner (docs/spec/ui-settings.md, Connect a runner): one panel, the same in Settings and in
// onboarding (which has no Close), that takes the person from a bare machine to a connected runner. Where it runs
// decides the steps: what the machine needs (a server's, with sudo, its account included), the command with a new pool
// token (made when the panel opens, shown once), whose questions in the terminal do the rest, then Waiting for your
// runner, which turns into Connected once the runner's first heartbeat comes down the stream (the pools read refetches
// on the project's hint, `@/api/pool-queries`).

const WHERE = [
  {
    value: "computer",
    title: "My computer",
    help: "Windows, macOS or Linux, under your own account. It starts when you sign in.",
  },
  {
    value: "server",
    title: "A Linux server",
    help: "A cloud VM or a dedicated machine. The runner gets an account of its own and starts at boot.",
  },
  {
    value: "existing",
    title: "A machine already running a fact runner",
    help: "Add this pool to its runner, which takes it within seconds.",
  },
] as const;

interface SetupStep {
  id: string;
  title?: string;
  content: ReactNode;
}

/** What to do right before the command: whose shell it runs in. */
function BeforeCommand({
  where,
  account,
  runType,
}: {
  where: Where;
  account: string;
  runType: RunType;
}) {
  if (where === "computer") return null;
  if (where === "existing") {
    return (
      <p className="text-sm">Run it on that machine, signed in as the account its runner uses.</p>
    );
  }
  return (
    <>
      <p className="text-sm">
        Switch to the runner&apos;s account. If sudo asks for a password, it is yours:
      </p>
      <Code text={switchAccount(account)} label="The account switch" />
      <p className="text-sm">
        Then, in that shell, {runType === "docker" && "start its Docker, "}install the runner and
        join this pool:
      </p>
    </>
  );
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
  const [where, setWhere] = useState<Where>("computer");
  const [os, setOs] = useState<MachineOs>(thisOs);
  const [account, setAccount] = useState(SERVER_ACCOUNT);
  const [firstName] = useState(
    () => replaces?.name ?? nextRunnerName(pools.data?.find((p) => p.name === key)),
  );
  const token = useConnectToken(project, pool, firstName, replaces);
  const record = token.created?.record;
  const runner = pools.data
    ?.find((p) => p.name === key)
    ?.connections?.find((each) => each.token_id === record?.id);

  const command = () => {
    if (!token.created) return undefined;
    const join = joinCommand({
      api: window.location.origin,
      pool: key,
      token: token.created.token,
      runType,
    });
    if (where === "existing") return join;
    if (!version.data) return undefined;
    const install = installCommand(version.data.factory_sha);
    return where === "server"
      ? serverInstall(account, runType, install, join)
      : `${install}\n${join}`;
  };

  const steps: SetupStep[] = [
    {
      id: "where",
      content: (
        <RadioCards title="Where will it run?" value={where} options={WHERE} onChange={setWhere} />
      ),
    },
  ];
  if (where === "server") {
    steps.push({
      id: "server",
      title: "Prepare the server",
      content: <PrepareServer account={account} onAccount={setAccount} runType={runType} />,
    });
  } else if (where === "computer") {
    steps.push({
      id: "requirements",
      title: "Install what it needs",
      content: <Requirements os={os} onOs={setOs} />,
    });
  }
  steps.push({
    id: "command",
    title: where === "existing" ? "Join this pool" : "Install the runner",
    content: (
      <>
        <BeforeCommand where={where} account={account} runType={runType} />
        {replaces && token.created && (
          <p className="text-sm">
            This command has a new token. The one made before no longer works.
          </p>
        )}
        <RunnerCommand command={command()} token={token} firstName={firstName} />
        <p className="text-sm">
          It then asks the rest in the terminal: Docker or not, how many tasks at once, the
          harnesses and how each signs in. Secrets stay on the machine; fact never sees them.
        </p>
      </>
    ),
  });
  steps.push({
    id: "waiting",
    title: runner ? "Your runner is connected" : "Waiting for your runner",
    content: (
      <RunnerWaiting
        connected={runner && { machine: runner.machine_id, slots: runner.slots }}
        where={where}
        account={account}
        runType={runType}
      />
    ),
  });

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
      <ol className="flex flex-col gap-5">
        {steps.map((step, index) => (
          <Step key={step.id} n={index + 1} title={step.title}>
            {step.content}
          </Step>
        ))}
      </ol>
    </Surface>
  );
}
