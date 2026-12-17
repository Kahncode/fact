import type { MachineOs, RunType } from "@/lib/runners";

// What Connect a runner has a machine run before the runner itself (docs/spec/ui-settings.md, Connect a
// runner): uv on any OS, and on a Linux server the block root runs once. The server block is for Debian and Ubuntu.

/** The Linux account the server steps suggest for the runner. */
export const SERVER_ACCOUNT = "fact";

const ACCOUNT = /^[a-z_][a-z0-9_-]{0,31}$/;

/** What is wrong with a Linux account's name, or undefined: it goes into commands root runs, so nothing else passes. */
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

/** What root runs once on a server: git, Docker (a `local` pool: git LFS), the runner's account, and its services from boot. */
export function prepareServer(account: string, runType: RunType): string {
  const docker = runType === "docker";
  return [
    `# ${docker ? "git and Docker" : "git and git LFS"}, if missing`,
    `apt-get update && apt-get install -y curl git${docker ? "" : " git-lfs"}`,
    ...(docker ? ["command -v docker >/dev/null || curl -fsSL https://get.docker.com | sh"] : []),
    "",
    "# An account for the runner, without admin rights",
    `id ${account} >/dev/null 2>&1 || useradd --create-home --shell /bin/bash ${account}`,
    ...(docker ? [`usermod -aG docker ${account}`] : []),
    "",
    "# Keep its services running from boot, with nobody signed in",
    `loginctl enable-linger ${account}`,
  ].join("\n");
}

/** uv, then the runner: in one shell, whose PATH does not have uv's folder yet. */
export function serverInstall(install: string, join: string): string {
  return [uvInstall("linux"), 'export PATH="$HOME/.local/bin:$PATH"', install, join].join("\n");
}
