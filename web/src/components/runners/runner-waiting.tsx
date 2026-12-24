import { Callout } from "@/components/ui/callout";
import type { Where } from "@/lib/runner-setup";
import type { RunType } from "@/lib/runners";

// Connect a runner's last step: the wait for the first heartbeat, with what to check when none comes, then Connected.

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
  connected: { machine: string; slots: number } | undefined;
  where: Where;
  account: string;
  runType: RunType;
}) {
  if (connected) {
    return (
      <Callout tone="success" role="status">
        Connected: <code>{connected.machine}</code>, {connected.slots}{" "}
        {connected.slots === 1 ? "slot" : "slots"}.
      </Callout>
    );
  }
  return (
    <>
      <p role="status" className="flex items-center gap-2 text-sm text-muted-foreground">
        <span
          aria-hidden="true"
          className="size-4 rounded-full border-2 border-sage-soft border-t-primary motion-safe:animate-spin"
        />
        Waiting for your runner to connect. It takes about a minute once the commands are done.
      </p>
      <NothingYet where={where} account={account} runType={runType} />
    </>
  );
}
