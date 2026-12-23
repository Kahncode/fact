import type { Schemas } from "@/api/client";
import type { Status } from "@/lib/status";
import { STATUS_LABELS, STATUS_TONES, type TaskStatusName } from "@/lib/task-states";

// A task's one state (docs/spec/ui-tasks.md, Task state), the same on the Tasks list, its page and the
// Queue: Idea, Planning (a planning run open on it), Planned, Ready, Running, Needs you, In review, Done or Dropped,
// written by the UI from the API's structured fields (never a hold sentence from the API). What holds a ready task
// (the tasks it waits on, a parent not ready, a paused project, a full pool, ...) is its detail line, never a state;
// Needs you is a task held for a person (`fact:needs-human`, the failure cap). The detail line holds a few words,
// links or a number: a PR, the tasks it waits on, its place in the queue.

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
  | { lineType: "blocks"; keys: readonly string[] }
  /** A chat open on the task holds it from the scheduler: the line links to the chat. */
  | { lineType: "chat"; taskKey: string };

export interface TaskStatus {
  state: TaskStatusName;
  label: string;
  /** The status its dot shows. */
  tone: Status;
  detail?: StatusDetail | undefined;
  /** The run the status is about, while one goes: the status links to it. */
  runId?: string | undefined;
}

function status(state: TaskStatusName, detail?: StatusDetail, runId?: string): TaskStatus {
  return { state, label: STATUS_LABELS[state], tone: STATUS_TONES[state], detail, runId };
}

const text = (words: string): StatusDetail => ({ lineType: "text", text: words });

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

/** A run going on, in its own words: what it waits for, else where it is (the Scheduled view's Last run). */
export function runWords(run: TaskRun): string {
  switch (run.waiting_for) {
    case "gate":
      return "Waiting for you";
    case "review":
      return "Waiting for review";
    case "ci":
      return "Waiting for CI";
    default:
      break;
  }
  if (run.status === "queued") return "Starting";
  if (run.status === "waiting") return "Waiting";
  return run.stage?.label ?? "Running";
}

/** The state of a task while a run of it goes: Planning, Needs you at a gate, In review, else Running. */
function goingStatus(run: TaskRun): TaskStatus {
  const runId = run.id;
  if (run.trigger === "plan") return status("planning", undefined, runId);
  switch (run.waiting_for) {
    case "gate":
      return status("needs_you", text("waiting for you"), runId);
    case "review":
      return status("in_review", openPR(run), runId);
    case "ci":
      return status("running", openPR(run) ?? text("waiting for CI"), runId);
    default:
      break;
  }
  const words = runWords(run);
  return status("running", words === "Running" ? undefined : text(words.toLowerCase()), runId);
}

/**
 * Why a task held for a person is: its last run's end, its failures in a row, or a task for a person. A chat's run
 * (`plan`) never released the hold: while that chat is open (going, or holding a draft) the line says so, and once it
 * is settled the line says what held the task before it, from its newest run that is not a chat's.
 */
function needsYouDetail(task: Task): StatusDetail {
  let run = task.last_run;
  if (run?.trigger === "plan") {
    if (isHumanTask(task)) return text("a task for you");
    if (run.chat_open) return text("a chat is open on it");
    run = task.last_work_run;
  }
  if (!run) return text("a task for you");
  if (run.outcome === "failed" && task.failed_runs > 1) {
    return text(`failed ${String(task.failed_runs)} times in a row`);
  }
  const prClosed = run.prs?.some((pr) => pr.state === "closed");
  const ended: Record<string, string> = {
    stopped: "run stopped",
    needs_human: "run needs you",
    failed: "run failed",
    nothing_to_do: "nothing to do",
    succeeded: prClosed ? "PR closed" : "PR not merged",
  };
  return text(ended[run.outcome ?? ""] ?? "run ended");
}

/** The words of a hold that is not a person's: a ready task's detail line. */
const HOLD_WORDS: Partial<Record<NonNullable<Task["hold"]>, string>> = {
  paused: "project paused",
  incompatible: "incompatible fact version",
  factory: "held by a factory problem",
  cap: "pool full",
  runners: "no runner free",
  pool_paused: "pool paused",
};

/** The tasks it waits on: its open sub-issues as a count when that is all, else the keys. */
function waitingDetail(task: Task, keys: readonly string[]): StatusDetail {
  if (isParentAtWork(task, keys)) return text(plural(task.sub_issues.length, "open sub-issue"));
  return { lineType: "keys", keys };
}

/** A held task: Needs you when a person holds it, else Ready with what holds it as its detail. */
function heldStatus(task: Task): TaskStatus {
  const hold = task.task_hold ?? task.hold;
  switch (hold) {
    case "needs_human":
      return status("needs_you", needsYouDetail(task));
    case "failure_cap":
      return status("needs_you", text(`failed ${String(task.failed_runs)} times in a row`));
    case "dependency":
      return status(
        "ready",
        waitingDetail(task, task.waiting_on?.length ? task.waiting_on : task.blocked_by),
      );
    case "parent": {
      const keys = task.gated_by ? [task.gated_by] : task.blocked_by.slice(0, 1);
      return status("ready", { lineType: "keys", keys });
    }
    case "chat_open":
      return status("ready", { lineType: "chat", taskKey: task.key });
    default:
      break;
  }
  const words = hold ? HOLD_WORDS[hold] : undefined;
  if (words) return status("ready", text(words));
  if (task.sub_issues.length > 0) {
    return status("ready", text(plural(task.sub_issues.length, "open sub-issue")));
  }
  return status("ready", text("not started yet"));
}

/** Why a task closed without being done: not planned, a duplicate, or dropped (an internal task's, from fact). */
const DROPPED_REASONS = new Set(["not_planned", "duplicate", "dropped"]);

/**
 * A closed task: Done when completed (or, with no reason known, its PR merged), Dropped when closed without being done,
 * else Closed (its tracker deleted it or moved it elsewhere).
 */
function closedStatus(task: Task): TaskStatus {
  const merged = task.last_run?.prs?.find((pr) => pr.state === "merged");
  const reason = task.close_reason ?? "";
  if (DROPPED_REASONS.has(reason)) return status("dropped");
  if (reason === "completed" || (!reason && merged)) {
    return status("done", merged && { lineType: "pr", pr: merged });
  }
  return status("closed");
}

/** An open task the queue does not place: read from its API state alone. */
function stateStatus(task: Task, blocks: readonly string[]): TaskStatus {
  switch (task.state) {
    case "idea":
      return status("idea");
    case "needs_human":
      return status("needs_you", needsYouDetail(task));
    case "blocked":
      return status("ready", waitingDetail(task, task.blocked_by));
    case "running":
      return status("running");
    case "ready":
      return status("ready");
    default:
      // a human task waiting to be due names what it waits on (docs/spec/ui-tasks.md, Task state)
      if (isHumanTask(task) && task.blocked_by.length > 0) {
        return status("planned", { lineType: "keys", keys: task.blocked_by });
      }
      return status(
        "planned",
        blocks.length > 0 ? { lineType: "blocks", keys: blocks } : undefined,
      );
  }
}

/** Whether the task is a human task (`type:human`): only a person does it, and it waits planned until it is due. */
function isHumanTask(task: Pick<Task, "labels">): boolean {
  return task.labels.some((label) => label.toLowerCase() === "type:human");
}

const PLANNED_LABEL = "fact:planned";

/** Whether the task is a scheduled task a person switched off: `fact:planned` on its row, so it ignores its fires. */
export function isScheduleOff(task: Pick<Task, "labels" | "schedule">): boolean {
  return (
    Boolean(task.schedule) && task.labels.some((label) => label.toLowerCase() === PLANNED_LABEL)
  );
}

/**
 * The task's state. `after` places a held task in Next up optimistically, once the tasks it names finish; `blocks`
 * are the open tasks waiting on a planned one.
 */
export function taskStatus(
  task: Task,
  after?: readonly string[],
  blocks: readonly string[] = [],
): TaskStatus {
  if (task.state === "closed") return closedStatus(task);
  const run = task.last_run;
  // a chat never releases a hold: a held task's open planning run leaves it Needs you, with its held card
  const heldForChat = run?.trigger === "plan" && task.state === "needs_human";
  if (run && run.status !== "finished" && !heldForChat) return goingStatus(run);
  if (heldForChat) {
    return status(
      "needs_you",
      needsYouDetail(task),
      run.status === "finished" ? undefined : run.id,
    );
  }
  if (task.queue === "running") return status("running", text("starting"));
  if (task.state === "idea") return status("idea");
  if (after) return status("ready", { lineType: "after", keys: after });
  if (task.queue === "next") {
    return status(
      "ready",
      task.position ? { lineType: "position", position: task.position } : undefined,
    );
  }
  if (task.queue === "held") return heldStatus(task);
  // a scheduled task waiting for its next fire is on (Ready) unless a person switched it off (Planned)
  if (task.schedule && (task.queue === "not_ready" || task.state === "planned")) {
    return isScheduleOff(task) ? status("planned") : status("ready");
  }
  return stateStatus(task, blocks);
}

/** The held groups of the Queue view, in the order a person can act on them first. */
export const HELD_GROUPS = [
  "Needs you",
  "Waiting on other tasks",
  "Parents with open sub-issues",
  "Parent not ready",
  "Chat open",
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
    case "chat_open":
      return "Chat open";
    case "paused":
    case "budget":
      return "Paused";
    case "incompatible":
      return "Incompatible fact version";
    case "factory":
      return "Held by a factory problem";
    default:
      return "Not started yet";
  }
}
