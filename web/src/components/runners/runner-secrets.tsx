import { AgentInstalls } from "@/components/runners/agent-setup";
import { Code, External, OsTabs } from "@/components/runners/setup-parts";
import type { AgentId } from "@/lib/agents";
import { CLAUDE_TOKEN, envFiles, envLines, type MachineOs, type RunType } from "@/lib/runners";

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
  agents,
  runType,
}: {
  where: Where;
  /** The server's account for the runner. */
  account: string;
  os: MachineOs;
  onOs: (os: MachineOs) => void;
  project: string;
  pool: string;
  secrets: readonly string[];
  agents: readonly AgentId[];
  runType: RunType;
}) {
  const files = envFiles(os, project, pool);
  return (
    <>
      {where === "existing" && (
        <>
          <p className="text-sm">Skip this if its runner already has them.</p>
          <OsTabs os={os} onOs={onOs} />
          <AgentInstalls agents={agents} os={os} runType={runType} />
        </>
      )}
      {secrets.includes(CLAUDE_TOKEN) && (
        <>
          <p className="text-sm">
            {where === "server" ? (
              <>
                Make a Claude token: still as <code>{account}</code>, run this. It gives a link to
                open in your own browser and asks for the code you get there, then prints the token.
              </>
            ) : (
              "Make a Claude token: run this and sign in. It prints the token."
            )}
          </p>
          <Code text="claude setup-token" label="The Claude token command" />
        </>
      )}
      {agents.includes("codex") && (
        <p className="text-sm">
          Codex signs in with an OpenAI API key:{" "}
          <External href="https://platform.openai.com/api-keys">make one</External>.
        </p>
      )}
      {agents.includes("pi") && (
        <p className="text-sm">Pi signs in with your model provider&apos;s API key.</p>
      )}
      {where === "server" ? (
        <>
          <p className="text-sm">Then open the runner&apos;s secrets file:</p>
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
