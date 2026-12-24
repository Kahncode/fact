import type { MachineOs, RunType } from "@/lib/runners";

import accountText from "../../../core/src/fact/core/rootless_docker/account.txt?raw";
import prepareServerText from "../../../core/src/fact/core/rootless_docker/prepare_server.txt?raw";

// What Connect a runner has a machine run before the runner itself (docs/spec/ui-settings.md, Connect a
// runner): uv on any OS, and on a Linux server the block that needs sudo, for Debian and
// Ubuntu. Each can run again without harm. The rootless Docker steps are the files `fact runner join` prints too
// (`fact.core.machine_docker`), so the two never differ.

/** The machine a person connects: their computer, a Linux server, or one whose runner joins another pool. */
export type Where = "computer" | "server" | "existing";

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

/** One of the rootless Docker texts, for this account (LF in a Windows checkout too, as it goes to a Linux shell). */
function rootlessSteps(text: string, account: string): string {
  return text.replaceAll("\r\n", "\n").trim().replaceAll("<account>", account);
}

/**
 * What a person with sudo runs on a server: git, git LFS, what rootless Docker needs (but for a `local` pool), the
 * runner's account, and its services from boot. Safe to run again. One `&&` list, which the shell reads whole before it
 * runs any of it: sudo's password prompt cannot swallow pasted lines, and a failure stops the rest.
 */
export function prepareServer(account: string, runType: RunType): string {
  if (runType === "docker") return rootlessSteps(prepareServerText, account);
  return [
    "# git, git LFS, if missing",
    "sudo apt-get update &&",
    "sudo apt-get install -y curl git git-lfs &&",
    "",
    "# The runner's account, if missing: no password, no admin rights",
    `{ id ${account} >/dev/null 2>&1 || sudo useradd --create-home --shell /bin/bash ${account}; } &&`,
    "",
    "# Keeps its services running from boot, with nobody signed in",
    `sudo loginctl enable-linger ${account}`,
  ].join("\n");
}

/** Opens the account's own shell with the person's sudo password: the account has none, so `su` could not. */
export function switchAccount(account: string): string {
  return `sudo -iu ${account}`;
}

/**
 * What the account runs: its own rootless Docker (but for a `local` pool), uv if missing, then the runner. One `&&`
 * list, its last command asking its questions once the rest is done. The shell may have started without their folder in
 * its PATH, which the runner's service keeps: added first, once.
 */
export function serverInstall(
  account: string,
  runType: RunType,
  install: string,
  join: string,
): string {
  const runner = [
    "# Installs uv, if missing, then the runner, and joins this pool",
    '{ [[ ":$PATH:" == *":$HOME/.local/bin:"* ]] || export PATH="$HOME/.local/bin:$PATH"; } &&',
    `{ command -v uv >/dev/null || ${uvInstall("linux")}; } &&`,
    `${install} &&`,
    join,
  ].join("\n");
  return runType === "docker" ? `${rootlessSteps(accountText, account)} &&\n\n${runner}` : runner;
}
