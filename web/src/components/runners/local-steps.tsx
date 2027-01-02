import type { ConnectSteps } from "@/components/runners/connect-runner";
import { RunnerCommand } from "@/components/runners/runner-command";
import { RunnerWaiting } from "@/components/runners/runner-waiting";
import { ReplacedTokenNote, Step } from "@/components/runners/setup-parts";
import { localJoinCommand } from "@/lib/runners";

// Connect a runner's steps on a local factory (docs/spec/connecting-a-runner.md, Connecting a local project): the
// command, which joins the pool to `fact dev`'s own runner, and the wait. Nothing to install, no question of where.

export function LocalSteps({
  poolKey,
  runType,
  replacing,
  token,
  firstName,
  runner,
}: ConnectSteps) {
  const command =
    token.created && localJoinCommand({ pool: poolKey, token: token.created.token, runType });
  return (
    <>
      <Step n={1} title="Join this pool">
        <p className="text-sm">Run it in your checkout of fact, on this machine.</p>
        {replacing && token.created && <ReplacedTokenNote />}
        <RunnerCommand command={command} token={token} firstName={firstName} />
        <p className="text-sm">
          It then asks the rest in the terminal: Docker or not, how many tasks at once, the
          harnesses and how each signs in. Secrets stay in that checkout&apos;s <code>.env</code>.
        </p>
      </Step>
      <Step n={2} title={runner ? "Your runner is connected" : "Waiting for your runner"}>
        <RunnerWaiting
          connected={runner}
          waiting="Waiting for your runner to connect. It takes a few seconds once the command is done."
        >
          <li>
            Check that <code>uv run fact dev</code> is running in that checkout: the output says
            what the runner waits for.
          </li>
          {runType === "docker" && (
            <li>
              Run <code>docker ps</code>. If it fails, start Docker.
            </li>
          )}
        </RunnerWaiting>
      </Step>
    </>
  );
}
