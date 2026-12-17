import { agentsToInstall, type AgentId } from "@/lib/agents";
import type { MachineOs, RunType } from "@/lib/runners";

// What Connect a runner has a machine run before the runner itself (docs/spec/ui-settings.md, Connect a
// runner): uv on any OS, and on a Linux server the block that needs sudo, for Debian and
// Ubuntu. Each can run again without harm.

/** The Linux account the server steps suggest for the runner. */
export const SERVER_ACCOUNT = "fact";

const ACCOUNT = /^[a-z_][a-z0-9_-]{0,31}$/;

/** What is wrong with a Linux account's name, or undefined: it goes into commands run with sudo, so nothing else passes. */
export function accountError(name: string): string | undefined {
  if (name === "root") return "Use an account of its own, not root.";
  if (ACCOUNT.test(name)) return undefined;
  return "Use lowercase letters, digits, - and _, starting with a letter: 32 at most.";
}

const UV_INSTALL: Record<MachineOs, string> = {
  windows: 'powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"',
  macos: "curl -LsSf https://astral.sh/uv/install.sh | sh",
  linux: "curl -LsSf https://astral.sh/uv/install.sh | sh",
};

/** uv's official one-line install. */
export function uvInstall(os: MachineOs): string {
  return UV_INSTALL[os];
}

/**
 * What a person with sudo runs on a server: git, Docker (a `local` pool: git LFS), the runner's account, and its
 * services from boot. Safe to run again. One `&&` list, which the shell reads whole before it runs any of it: sudo's
 * password prompt cannot swallow pasted lines, and a failure stops the rest.
 */
export function prepareServer(account: string, runType: RunType): string {
  const docker = runType === "docker";
  return [
    `# ${docker ? "git and Docker" : "git and git LFS"}, if missing`,
    "sudo apt-get update &&",
    `sudo apt-get install -y curl git nano${docker ? "" : " git-lfs"} &&`,
    ...(docker
      ? ["{ command -v docker >/dev/null || curl -fsSL https://get.docker.com | sudo sh; } &&"]
      : []),
    "",
    "# The runner's account, if missing: no password, no admin rights",
    `{ id ${account} >/dev/null 2>&1 || sudo useradd --create-home --shell /bin/bash ${account}; } &&`,
    ...(docker ? [`sudo usermod -aG docker ${account} &&`] : []),
    "",
    "# Keep its services running from boot, with nobody signed in",
    `sudo loginctl enable-linger ${account}`,
  ].join("\n");
}

/** Opens the account's own shell with the person's sudo password: the account has none, so `su` could not. */
export function switchAccount(account: string): string {
  return `sudo -iu ${account}`;
}

/**
 * uv and the agents if missing, then the runner; one `&&` list, as an agent's installer may ask a question. The shell
 * may have started without their folder in its PATH, which the runner's service keeps: added first, once.
 */
export function serverInstall(
  install: string,
  join: string,
  agents: readonly AgentId[],
  runType: RunType,
): string {
  return [
    '{ [[ ":$PATH:" == *":$HOME/.local/bin:"* ]] || export PATH="$HOME/.local/bin:$PATH"; }',
    `{ command -v uv >/dev/null || ${uvInstall("linux")}; }`,
    ...agentsToInstall(agents, runType).map(
      (agent) => `{ command -v ${agent.command} >/dev/null || ${agent.install.linux}; }`,
    ),
    install,
    join,
  ].join(" &&\n");
}
