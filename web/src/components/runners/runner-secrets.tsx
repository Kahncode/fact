import { Code, OsTabs } from "@/components/runners/setup-parts";
import { CLAUDE_TOKEN, envFiles, envLines, type MachineOs } from "@/lib/runners";

// Connect a runner's secrets step: where each value comes from, when fact knows it, and the file it goes in on that OS.

export type Where = "computer" | "server" | "existing";

export function RunnerSecrets({
  where,
  account,
  os,
  onOs,
  project,
  pool,
  secrets,
}: {
  where: Where;
  /** The server's account for the runner. */
  account: string;
  os: MachineOs;
  onOs: (os: MachineOs) => void;
  project: string;
  pool: string;
  secrets: readonly string[];
}) {
  const files = envFiles(os, project, pool);
  return (
    <>
      {where === "existing" && (
        <>
          <p className="text-sm">Skip this if its runner already has them.</p>
          <OsTabs os={os} onOs={onOs} />
        </>
      )}
      {secrets.includes(CLAUDE_TOKEN) && (
        <>
          <p className="text-sm">
            Make a Claude token: on a computer with Claude Code and a browser, run this and sign in.
            It prints the token.
          </p>
          <Code text="claude setup-token" label="The Claude token command" />
        </>
      )}
      {where === "server" ? (
        <>
          <p className="text-sm">
            On the server, still as <code>{account}</code>, open the runner&apos;s secrets file:
          </p>
          <Code text={`nano ${files.shared}`} label="The secrets file" />
        </>
      ) : (
        <p className="text-sm">
          Open the runner&apos;s secrets file, which the command above made:{" "}
          <code className="break-all">{files.shared}</code>
        </p>
      )}
      <p className="text-sm">
        Add {secrets.length === 1 ? "this line, its value" : "these lines, each value"} after the{" "}
        <code>=</code>, then save. The runner reads it within a minute.
      </p>
      <Code text={envLines(secrets)} label="The secrets" />
      <p className="text-xs text-muted-foreground">
        fact never sees the values. Every project on that runner shares this file: put a key only
        this project uses in <code className="break-all">{files.own}</code> instead.
      </p>
    </>
  );
}
