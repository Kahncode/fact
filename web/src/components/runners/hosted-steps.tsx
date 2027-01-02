import { useState, type ReactNode } from "react";

import type { ConnectSteps } from "@/components/runners/connect-runner";
import { PrepareServer } from "@/components/runners/prepare-server";
import { Requirements } from "@/components/runners/requirements";
import { RunnerCommand } from "@/components/runners/runner-command";
import { HostedTroubleshooting, RunnerWaiting } from "@/components/runners/runner-waiting";
import { Code, ReplacedTokenNote, Step } from "@/components/runners/setup-parts";
import { RadioCards } from "@/components/ui/radio-cards";
import { SERVER_ACCOUNT, serverInstall, switchAccount, type Where } from "@/lib/runner-setup";
import { installCommand, joinCommand, thisOs, type MachineOs, type RunType } from "@/lib/runners";

// Connect a runner's steps on a hosted factory: where it runs decides them. What the machine needs (a server's, with
// sudo, its account included), the command, whose questions in the terminal do the rest, then the wait.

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
    help: "Add this pool to the runner, which takes it within seconds.",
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
      <p className="text-sm">Run it on that machine, signed in as the account the runner uses.</p>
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

export function HostedSteps({
  poolKey,
  runType,
  replacing,
  token,
  firstName,
  runner,
  factorySha,
}: ConnectSteps & {
  /** Undefined while the version could not be read: no install line yet. */
  factorySha: string | undefined;
}) {
  const [where, setWhere] = useState<Where>("computer");
  const [os, setOs] = useState<MachineOs>(thisOs);
  const [account, setAccount] = useState(SERVER_ACCOUNT);
  const command = () => {
    if (!token.created) return undefined;
    const join = joinCommand({
      api: window.location.origin,
      pool: poolKey,
      token: token.created.token,
      runType,
    });
    if (where === "existing") return join;
    if (factorySha === undefined) return undefined;
    const install = installCommand(factorySha);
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
        {replacing && token.created && <ReplacedTokenNote />}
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
        connected={runner}
        waiting="Waiting for your runner to connect. It takes about a minute once the commands are done."
      >
        <HostedTroubleshooting where={where} account={account} runType={runType} />
      </RunnerWaiting>
    ),
  });

  return steps.map((step, index) => (
    <Step key={step.id} n={index + 1} title={step.title}>
      {step.content}
    </Step>
  ));
}
