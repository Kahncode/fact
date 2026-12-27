import { Callout } from "@/components/ui/callout";
import type { Where } from "@/lib/runner-setup";
import type { Runner, RunType } from "@/lib/runners";

// Connect a runner's last step: the wait for the first heartbeat, with what to check when none comes, then Connected,
// and the project's first load on it (docs/spec/ui-settings.md, Connect a runner).

function Waiting({ children }: { children: string }) {
  return (
    <p role="status" className="flex items-center gap-2 text-sm text-muted-foreground">
      <span
        aria-hidden="true"
        className="size-4 rounded-full border-2 border-sage-soft border-t-primary motion-safe:animate-spin"
      />
      {children}
    </p>
  );
}

/** Whether the project runs on the connected runner: nothing to say once it does. */
function ProjectLoad({ runner }: { runner: Runner }) {
  if (runner.serving_state === "loading") {
    return (
      <Waiting>Loading the project on it. Building a sandbox image takes a few minutes.</Waiting>
    );
  }
  if (!runner.serving_state) return null;
  return (
    <Callout tone="error" role="alert">
      {runner.hold}
    </Callout>
  );
}

function NothingYet({
  where,
  account,
  runType,
}: {
  where: Where;
  account: string;
  runType: RunType;
}) {
  const server = where === "server";
  return (
    <details className="text-sm">
      <summary className="cursor-pointer text-xs text-sage-ink">Troubleshooting</summary>
      <ul className="mt-2 flex list-disc flex-col gap-1 pl-5">
        <li>
          Run <code>fact runner status</code>
          {server && (
            <>
              {" "}
              as <code>{account}</code>
            </>
          )}
          : it says whether the runner is running and what it misses. <code>fact runner start</code>{" "}
          starts it.
        </li>
        {server && (
          <li>
            It says there is no systemd user session: type <code>exit</code> to go back to your own
            account, run the server setup again, then the two commands after it.
          </li>
        )}
        {runType === "docker" && (
          <li>
            Run <code>docker ps</code>. If it fails,{" "}
            {server ? (
              <>
                the Docker of <code>{account}</code> is not running: type <code>exit</code> to go
                back to your own account, run the server setup again, then the two commands after
                it.
              </>
            ) : (
              "start Docker."
            )}
          </li>
        )}
      </ul>
    </details>
  );
}

export function RunnerWaiting({
  connected,
  where,
  account,
  runType,
}: {
  connected: Runner | undefined;
  where: Where;
  account: string;
  runType: RunType;
}) {
  if (connected) {
    return (
      <>
        <Callout tone="success" role="status">
          Connected: <code>{connected.machine_id}</code>, {connected.slots}{" "}
          {connected.slots === 1 ? "slot" : "slots"}.
        </Callout>
        <ProjectLoad runner={connected} />
      </>
    );
  }
  return (
    <>
      <Waiting>
        Waiting for your runner to connect. It takes about a minute once the commands are done.
      </Waiting>
      <NothingYet where={where} account={account} runType={runType} />
    </>
  );
}
