import type { Schemas } from "@/api/client";
import { taskStatus } from "@/lib/task-status";
import type { TaskStatusName } from "@/lib/task-states";

// A planning session's draft (docs/spec/planning-sessions.md, Drafts): what a session whose run ended uncommitted
// keeps, the proposal, the conversation, the work branch and the agent's saved session. The API's `latest_draft`
// decides it the same way: the chat's last run (`lastSession`) ended without a commit, and its proposal was not settled
// (`isSettled`). The task's own work goes beside its chat: no work run changes anything here.

type Run = Schemas["RunOut"] | Schemas["RunDetail"];

const DISCARDED = "discarded";
const ANSWERED = "answered";
const ENDED = "ended";

function proposalState(run: Pick<Run, "outputs"> | undefined): string | null | undefined {
  return (run?.outputs ?? []).find((output) => output.key === "proposal")?.state;
}

/** Whether Discard deleted the run's draft: its `proposal` output says `discarded`. */
export function isDiscarded(run: Pick<Run, "outputs"> | undefined): boolean {
  return proposalState(run) === DISCARDED;
}

/** Whether an answer on the task settled the run's chat, its plan discarded, its conversation kept: `answered`. */
export function isAnswered(run: Pick<Run, "outputs"> | undefined): boolean {
  return proposalState(run) === ANSWERED;
}

/** Whether End chat ended the run's chat, which had nothing to write: its `proposal` output says `ended`. */
export function isEnded(run: Pick<Run, "outputs"> | undefined): boolean {
  return proposalState(run) === ENDED;
}

/** Whether the run's chat was settled uncommitted: by Discard, by End chat, or by an answer. */
export function isSettled(run: Pick<Run, "outputs"> | undefined): boolean {
  return isDiscarded(run) || isAnswered(run) || isEnded(run);
}

/**
 * Whether the task's chat holds a plan not committed: its last session has tasks to create, edit or close proposed,
 * or a `commit_title`, the subject its spec changes land under, which an answer on the card discards (docs/spec/planning-sessions.md, An answer).
 */
export function chatHoldsPlan(task: { runs: Schemas["RunOut"][] }): boolean {
  const last = lastSession(task.runs);
  if (!chatStarted(task) || !last) return false;
  const data = (last.outputs ?? []).find((output) => output.key === "proposal")?.data;
  const planned = (list: unknown) => Array.isArray(list) && list.length > 0;
  return (
    planned(data?.create) ||
    planned(data?.edit) ||
    planned(data?.close) ||
    Boolean(data?.commit_title)
  );
}

/** The last session of the task's chat: its newest planning run that is open, or that started. */
export function lastSession<
  R extends Pick<Run, "trigger" | "status" | "started_at" | "created_at">,
>(runs: R[]): R | undefined {
  return runs
    .filter((run) => run.trigger === "plan" && (run.status !== "finished" || run.started_at))
    .sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))[0];
}

/** Whether the run is a planning run that ended uncommitted and not discarded: it holds the task's draft. */
export function holdsDraft(run: Run | undefined): boolean {
  return (
    run?.trigger === "plan" &&
    run.status === "finished" &&
    run.outcome !== "succeeded" &&
    !isSettled(run)
  );
}

/** Whether the task holds a draft: its chat's last session does (Open chat, Discard draft). */
export function hasDraft(task: { runs: Schemas["RunOut"][] }): boolean {
  return holdsDraft(lastSession(task.runs));
}

/** Whether the task's chat has started: its last session is still open, or holds a draft. */
export function chatStarted(task: { runs: Schemas["RunOut"][] }): boolean {
  const last = lastSession(task.runs);
  return (last !== undefined && last.status !== "finished") || holdsDraft(last);
}

/** The states of a task still to plan; a dropped one's session starts afresh. Past them, its session is a chat. */
const TO_PLAN: ReadonlySet<TaskStatusName> = new Set(["idea", "planning", "planned", "dropped"]);

/** Whether the task is still to plan: Plan, not Chat. */
export function isToPlan(task: Schemas["TaskDetail"]): boolean {
  return TO_PLAN.has(taskStatus(task).state);
}

/**
 * The label of the action that opens a task's chat (docs/spec/ui-tasks.md, Actions by state): Open chat once its chat
 * has started (`chatStarted`), Plan up to `Planned`, Chat once the task is past it (ready, held for a person, ...).
 */
export function planLabel(task: Schemas["TaskDetail"]): string {
  if (chatStarted(task)) return "Open chat";
  return isToPlan(task) ? "Plan" : "Chat";
}
