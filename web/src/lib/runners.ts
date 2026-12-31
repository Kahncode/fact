import type { Schemas } from "@/api/client";
import { apiDate, formatExact } from "@/lib/format";
import type { Status } from "@/lib/status";

// Settings' Runners section and Connect a runner (docs/spec/ui-settings.md, Runners; docs/spec/connecting-a-runner.md,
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

/** `--type local` only for a machine running the pool without a sandbox (`docker` is the default). */
function typeOption(runType: RunType): string {
  return runType === "local" ? " --type local" : "";
}

/** The join line of a hosted factory. */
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
  return `fact runner join --api ${api} --pool ${pool} --token ${token}${typeOption(runType)}`;
}

/** The join line of a local factory: `fact dev`'s own runner takes the pool, from the checkout it is run in. */
export function localJoinCommand({
  pool,
  token,
  runType,
}: {
  pool: string;
  token: string;
  runType: RunType;
}): string {
  return `uv run fact runner join --dev --pool ${pool} --token ${token}${typeOption(runType)}`;
}

/** The OS this browser runs on: the machine to connect is often this one. */
export function thisOs(): MachineOs {
  const platform = navigator.userAgent.toLowerCase();
  if (platform.includes("win")) return "windows";
  if (platform.includes("mac")) return "macos";
  return "linux";
}

/** The name Connect a runner suggests: "Runner <n>", one past the pool's runners and tokens waiting. */
export function nextRunnerName(pool: Pool | undefined): string {
  const taken = (pool?.connections?.length ?? 0) + (pool?.waiting?.length ?? 0);
  return `Runner ${String(taken + 1)}`;
}

/** What a quiet project's runners are, paused with nothing open: not serving it, which is no problem. */
export const IDLE = { status: "queued", label: "Idle" } as const;

/**
 * A runner's state in a word or two (Connected, Disconnected, Loading the project, Failed to load, Stopped, On hold, or
 * Idle while its project is `quiet`), and in `why` the runner's own text on what stops it, of any length.
 */
export function runnerState(
  runner: Runner,
  quiet = false,
): { status: Status; label: string; why?: string | null | undefined } {
  if (quiet) return IDLE;
  if (!runner.connected) return { status: "queued", label: "Disconnected" };
  if (runner.serving_state === "loading")
    return { status: "running", label: "Loading the project" };
  if (runner.serving_state) {
    const label = runner.serving_state === "failed" ? "Failed to load" : "Stopped";
    return { status: "failed", label, why: runner.hold };
  }
  if (runner.hold) return { status: "waiting", label: "On hold", why: runner.hold };
  return { status: "passed", label: "Connected" };
}

const HARNESS_NAMES: Record<string, string> = {
  "claude-code": "Claude Code",
  codex: "Codex",
  pi: "Pi",
};

/** How each harness the machine runs signs in, from its heartbeat: "Codex: missing". */
export function harnessSignIns(runner: Runner): { label: string; missing: boolean }[] {
  return Object.entries(runner.harness_sign_ins ?? {}).map(([harness, signIn]) => ({
    label: `${HARNESS_NAMES[harness] ?? harness}: ${signIn}`,
    missing: signIn === "missing",
  }));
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

/** The pool's priority and its cap on the runs going at once, each only when set: a pool of neither says nothing. */
export function poolLimits(pool: Pool): string {
  const cap = pool.max_concurrent_runs;
  return [
    pool.priority ? `Priority ${String(pool.priority)}` : "",
    typeof cap === "number" ? `${String(cap)} ${cap === 1 ? "run" : "runs"} at most` : "",
  ]
    .filter(Boolean)
    .join(" · ");
}

/**
 * Who paused the pool and since when: a person's pause (no end, `set_by` `person <who>`), fact's own for a machine not
 * set up for its work or an error in a workflow's code, which has a `file` (no end, `fact`), or a runner's usage reserve (until its window resets).
 */
export function pauseLabel(pause: NonNullable<Pool["pause"]>): string {
  const since = formatExact(apiDate(pause.set_at));
  const [setter = "", ...rest] = pause.set_by.split(" ");
  const who = rest.join(" ");
  if (setter === "person") return `Paused by a person · ${who}, ${since}`;
  if (setter === "fact" && pause.file)
    return `Paused by fact for an error in a workflow's code · ${since}`;
  if (setter === "fact") return `Paused by fact until a machine is set up · ${since}`;
  const until = pause.paused_until ? ` until ${formatExact(apiDate(pause.paused_until))}` : "";
  return `Paused by runner ${who}'s usage reserve${until}`;
}

/** Settings' Runners section's anchor: `settings#runners` opens Settings scrolled to it (Connect a runner's links). */
export const RUNNERS_ANCHOR = "runners";
