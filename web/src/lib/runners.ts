import type { Schemas } from "@/api/client";
import { apiDate, formatExact } from "@/lib/format";
import type { Status } from "@/lib/status";

// Settings' Runners section and Connect a runner (docs/spec/11-ui-and-notifications.md, Runners; docs/spec/19-cloud.md,
// Connecting a runner): what a pool card and a runner row say, and the commands a machine runs to join a pool. The
// pools read (`GET /api/v1/pools/{project}`) is their one source.

export type Pool = Schemas["RunnerPoolOut"];
export type Runner = Schemas["RunnerOut"];
export type RunType = "docker" | "local";
export type MachineOs = "windows" | "macos" | "linux";

/** fact's repository, which `uv tool install` installs the runner from, at the API's SHA. */
export const FACT_REPOSITORY = "https://github.com/Kahncode/fact";

/** A pool's own name, without its project: `default` for `acme/default`. */
export function poolName(key: string): string {
  return key.slice(key.indexOf("/") + 1);
}

/** The runner's install line, at the factory's version: never `main`. */
export function installCommand(sha: string): string {
  return `uv tool install "fact-cli @ git+${FACT_REPOSITORY}@${sha}#subdirectory=cli"`;
}

/** The join line: `--type local` only for a machine running the pool without a sandbox (`docker` is the default). */
export function joinCommand({
  api,
  pool,
  token,
  runType,
}: {
  api: string;
  pool: string;
  token: string;
  runType: RunType;
}): string {
  const type = runType === "local" ? " --type local" : "";
  return `fact runner join --api ${api} --pool ${pool} --token ${token}${type}`;
}

/** Where a secret's value comes from, when fact knows it. */
const SECRET_SOURCES: Record<string, string> = {
  CLAUDE_CODE_OAUTH_TOKEN: "claude setup-token",
};

/** The OS this browser runs on: the machine to connect is often this one. */
export function thisOs(): MachineOs {
  const platform = navigator.userAgent.toLowerCase();
  if (platform.includes("win")) return "windows";
  if (platform.includes("mac")) return "macos";
  return "linux";
}

/** The runner home per OS, as `fact runner join` makes it (`fact.core.runner_home.platform_data_dir`). */
const RUNNER_HOME: Record<MachineOs, string> = {
  windows: "%LOCALAPPDATA%\\fact",
  macos: "~/Library/Application Support/fact",
  linux: "~/.local/share/fact",
};

/** The runner's `.env` on that OS, for every project it serves, and the pool's own env file, which wins over it. */
export function envFiles(
  os: MachineOs,
  project: string,
  pool: string,
): { shared: string; own: string } {
  const separator = os === "windows" ? "\\" : "/";
  const at = (...parts: string[]) => [RUNNER_HOME[os], ...parts].join(separator);
  return { shared: at(".env"), own: at("pools", `${project}.${pool}.env`) };
}

/** The `.env` lines of the secrets the project's harnesses reference: names only, the values the person's. */
export function envLines(secrets: readonly string[]): string {
  return secrets
    .map((name) => {
      const source = SECRET_SOURCES[name];
      return source ? `${name}=   # from: ${source}` : `${name}=`;
    })
    .join("\n");
}

/**
 * The secrets a project onboarding scaffolds needs on its runner: it extends fact's stock workflows
 * (`extends: stock`), whose agents run Claude Code (`.fact/workflows/standard.py`).
 */
export const STOCK_SECRETS: readonly string[] = ["CLAUDE_CODE_OAUTH_TOKEN"];

/** The name Connect a runner suggests: "Runner <n>", one past the pool's runners and tokens waiting. */
export function nextRunnerName(pool: Pool | undefined): string {
  const taken = (pool?.connections?.length ?? 0) + (pool?.waiting?.length ?? 0);
  return `Runner ${String(taken + 1)}`;
}

/** A runner's state: Connected, Disconnected, or what holds it (Docker down, a secret missing). */
export function runnerState(runner: Runner): { status: Status; label: string } {
  if (!runner.connected) return { status: "queued", label: "Disconnected" };
  const missing = runner.missing_secrets ?? [];
  if (runner.hold) return { status: "waiting", label: runner.hold };
  if (missing.length > 0) return { status: "waiting", label: `Missing ${missing.join(", ")}` };
  return { status: "passed", label: "Connected" };
}

/** How a runner runs the pool, from its heartbeat. */
export function runTypeLabel(type: Runner["type"]): string | undefined {
  if (type === "docker") return "Docker";
  if (type === "local") return "Local";
  return undefined;
}

/** The pool's runners connected, and its slots free of the total they offer. */
export function poolLoad(pool: Pool): { connected: number; free: number; slots: number } {
  const connected = (pool.connections ?? []).filter((runner) => runner.connected);
  return {
    connected: connected.length,
    free: connected.reduce((sum, runner) => sum + runner.free, 0),
    slots: connected.reduce((sum, runner) => sum + runner.slots, 0),
  };
}

/** "1 runner connected", "2 runners connected". */
export function connectedLabel(count: number): string {
  return `${String(count)} ${count === 1 ? "runner" : "runners"} connected`;
}

/**
 * Who paused the pool and since when: a person's pause (no end, `set_by` `person <who>`) or a runner's usage reserve
 * (until its window resets).
 */
export function pauseLabel(pause: NonNullable<Pool["pause"]>): string {
  const since = formatExact(apiDate(pause.set_at));
  const [setter = "", ...rest] = pause.set_by.split(" ");
  const who = rest.join(" ");
  if (setter === "person") return `Paused by a person · ${who}, ${since}`;
  const until = pause.paused_until ? ` until ${formatExact(apiDate(pause.paused_until))}` : "";
  return `Paused by runner ${who}'s usage reserve${until}`;
}
