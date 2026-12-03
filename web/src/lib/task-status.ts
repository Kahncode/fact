import type { Schemas } from "@/api/client";
import { OUTCOME_LABELS } from "@/lib/run-status";
import { shortKey, taskRepo } from "@/lib/task-key";
import type { Status } from "@/lib/status";

// A task's status on the Tasks page, in a few words the UI writes from the API's structured fields (never a hold
// sentence from the API): while a run goes, the run's own words (Starting, its stage, Waiting for you, for review or
// CI); else its place in the queue (Ready, #n in queue), what holds it, Planned, or Done and
// Closed. An optional detail line holds only links or a number: a PR, the tasks it waits on, its place in the queue.
// Things that hold the whole project (paused, an incompatible fact, a factory problem) read in one word: the page's banner says why.

type Task = Schemas["TaskOut"];
type TaskRun = NonNullable<Task["last_run"]>;
type PR = Schemas["RunPR"];

export type StatusDetail =
  | { lineType: "text"; text: string }
  | { lineType: "pr"; pr: PR }
  | { lineType: "position"; position: number }
  /** Next up's optimistic place: once these finish. */
  | { lineType: "after"; keys: readonly string[] }
  /** The tasks it waits on, each shown with its own status. */
  | { lineType: "keys"; keys: readonly string[] }
  /** A planned task's contention: the open tasks that wait on it. */
  | { lineType: "blocks"; keys: readonly string[] };

export interface TaskStatus {
  label: string;
  /** The status its dot shows. */
  tone: Status;
  detail?: StatusDetail | undefined;
  /** The run the status is about, while one goes: the status links to it. */
  runId?: string | undefined;
}

const TONES = {
  queued: "queued",
  running: "running",
  waiting: "waiting",
  passed: "passed",
  failed: "failed",
} as const satisfies Record<Status, Status>;

function openPR(run: TaskRun | null | undefined): StatusDetail | undefined {
  const pr = run?.prs?.find((each) => each.state !== "merged" && each.state !== "closed");
  return pr ? { lineType: "pr", pr } : undefined;
}

/** Whether the only things the task waits on are its own open sub-issues: a parent being worked, not a blocked task. */
function isParentAtWork(task: Task, keys: readonly string[]): boolean {
  const subs = new Set(task.sub_issues.map((key) => key.toLowerCase()));
  return keys.length > 0 && keys.every((key) => subs.has(key.toLowerCase()));
}

function plural(count: number, one: string): string {
  return `${String(count)} ${one}${count === 1 ? "" : "s"}`;
}

/** A run going on, in its own words: what it waits for, else where it is. */
export function runStatus(run: TaskRun): TaskStatus {
  const runId = run.id;
  switch (run.waiting_for) {
    case "gate":
      return { label: "Waiting for you", tone: TONES.waiting, runId };
    case "review":
      return { label: "Waiting for review", tone: TONES.waiting, detail: openPR(run), runId };
    case "ci":
      return { label: "Waiting for CI", tone: TONES.running, detail: openPR(run), runId };
    default:
      break;
  }
  if (run.status === "queued") return { label: "Starting", tone: TONES.queued, runId };
  if (run.status === "waiting") return { label: "Waiting", tone: TONES.waiting, runId };
  return { label: run.stage?.label ?? "Running", tone: TONES.running, runId };
}

/** Why a task held for a person is: its last run's end, its failures in a row, or a task for a person. */
function needsYouDetail(task: Task): StatusDetail {
  const run = task.last_run;
  if (!run) return { lineType: "text", text: "a task for you" };
  if (run.outcome === "failed" && task.failed_runs > 1) {
    return { lineType: "text", text: `failed ${String(task.failed_runs)} times in a row` };
  }
  const prClosed = run.prs?.some((pr) => pr.state === "closed");
  const ended: Record<string, string> = {
    stopped: "run stopped",
    needs_human: "run needs you",
    failed: "run failed",
    nothing_to_do: "nothing to do",
    succeeded: prClosed ? "PR closed" : "PR not merged",
  };
  return { lineType: "text", text: ended[run.outcome ?? ""] ?? "run ended" };
}

/** What holds a task held, in a few words. */
function heldStatus(task: Task): TaskStatus {
  const waiting = { tone: TONES.queued };
  switch (task.task_hold ?? task.hold) {
    case "needs_human":
      return { label: "Needs you", tone: TONES.waiting, detail: needsYouDetail(task) };
    case "failure_cap":
      return {
        label: "Needs you",
        tone: TONES.waiting,
        detail: { lineType: "text", text: `failed ${String(task.failed_runs)} times in a row` },
      };
    case "dependency": {
      const keys = task.waiting_on?.length ? task.waiting_on : task.blocked_by;
      if (isParentAtWork(task, keys)) {
        const text = plural(task.sub_issues.length, "open sub-issue");
        return { label: "Parent", ...waiting, detail: { lineType: "text", text } };
      }
      return { label: "Waiting on", ...waiting, detail: { lineType: "keys", keys } };
    }
    case "parent": {
      const keys = task.gated_by ? [task.gated_by] : task.blocked_by.slice(0, 1);
      return { label: "Waiting on parent", ...waiting, detail: { lineType: "keys", keys } };
    }
    case "paused":
      return { label: "Paused", ...waiting };
    case "incompatible":
      return { label: "Incompatible", tone: TONES.failed };
    case "factory":
      return { label: "Factory problem", tone: TONES.failed };
    case "cap":
    case "runners":
    case "pool_paused":
      return { label: "Ready", tone: TONES.passed };
    default:
      break;
  }
  if (task.sub_issues.length > 0) {
    const detail = {
      lineType: "text" as const,
      text: plural(task.sub_issues.length, "open sub-issue"),
    };
    return { label: "Parent", ...waiting, detail };
  }
  const outcome = task.last_run?.outcome;
  const label = outcome ? (OUTCOME_LABELS[outcome] ?? outcome) : "Ended";
  return { label, ...waiting, detail: { lineType: "text", text: "not started yet" } };
}

function closedStatus(task: Task): TaskStatus {
  const merged = task.last_run?.prs?.find((pr) => pr.state === "merged");
  const done = task.close_reason === "completed" || (!task.close_reason && merged);
  if (!done) return { label: "Closed", tone: TONES.queued };
  return { label: "Done", tone: TONES.passed, detail: merged && { lineType: "pr", pr: merged } };
}

const PLANNED_LABEL = "fact:planned";

/** Whether the task is a scheduled task a person switched off: `fact:planned` on its row, so it ignores its fires. */
export function isScheduleOff(task: Pick<Task, "labels" | "schedule">): boolean {
  return (
    Boolean(task.schedule) && task.labels.some((label) => label.toLowerCase() === PLANNED_LABEL)
  );
}

/**
 * The task's status. `after` places a held task in Next up optimistically, once the tasks it names finish.
 */
export function taskStatus(
  task: Task,
  after?: readonly string[],
  blocks: readonly string[] = [],
): TaskStatus {
  if (task.state === "closed") return closedStatus(task);
  const run = task.last_run;
  if (run && run.status !== "finished") return runStatus(run);
  if (task.queue === "running") return { label: "Starting", tone: TONES.queued };
  if (after)
    return { label: "Ready", tone: TONES.passed, detail: { lineType: "after", keys: after } };
  if (task.queue === "next") {
    const detail = task.position
      ? { lineType: "position" as const, position: task.position }
      : undefined;
    return { label: "Ready", tone: TONES.passed, detail };
  }
  if (task.queue === "held") return heldStatus(task);
  // a scheduled task waiting for its next fire is on (Ready) unless a person switched it off (Planned)
  if (task.schedule && (task.queue === "not_ready" || task.state === "planned")) {
    return isScheduleOff(task)
      ? { label: "Planned", tone: TONES.queued }
      : { label: "Ready", tone: TONES.passed };
  }
  if (task.queue === "not_ready" || task.state === "planned") {
    const detail = blocks.length > 0 ? { lineType: "blocks" as const, keys: blocks } : undefined;
    return { label: "Planned", tone: TONES.queued, detail };
  }
  return { label: "Ready", tone: TONES.passed };
}

/** The held groups of the Queue view, in the order a person can act on them first. */
export const HELD_GROUPS = [
  "Needs you",
  "Waiting on other tasks",
  "Parents with open sub-issues",
  "Parent not ready",
  "Paused",
  "Incompatible fact version",
  "Held by a factory problem",
  "Not started yet",
] as const;

/** The held group a held task is listed under. */
export function heldGroup(task: Task): (typeof HELD_GROUPS)[number] {
  switch (task.task_hold ?? task.hold) {
    case "needs_human":
    case "failure_cap":
      return "Needs you";
    case "dependency":
      return isParentAtWork(task, task.waiting_on ?? [])
        ? "Parents with open sub-issues"
        : "Waiting on other tasks";
    case "parent":
      return "Parent not ready";
    case "paused":
      return "Paused";
    case "incompatible":
      return "Incompatible fact version";
    case "factory":
      return "Held by a factory problem";
    default:
      return "Not started yet";
  }
}

/** A task it waits on, as short as it reads: `#12` in the same repository, `docs-site#12` in another. */
export function waitKeyLabel(key: string, own: string): string {
  const repo = taskRepo(key);
  if (!repo || repo.toLowerCase() === taskRepo(own)?.toLowerCase()) return shortKey(key);
  return `${repo.split("/").pop() ?? repo}${shortKey(key)}`;
}

/** The open tasks of the list that wait on `task` through a blocked-by link or a `Depends on` line. */
export function blockedByTask(task: Task, all: Iterable<Task>): string[] {
  const own = task.key.toLowerCase();
  const waits = (other: Task) =>
    [...other.blocked_by, ...other.depends_on].some((key) => key.toLowerCase() === own);
  return [...all].filter(waits).map((other) => other.key);
}
