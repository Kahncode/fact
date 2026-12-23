import type { Schemas } from "@/api/client";
import { taskStatus } from "@/lib/task-status";
import type { TaskStatusName } from "@/lib/task-states";

// A planning session's draft (docs/spec/planning-sessions.md, Drafts): what a session whose run ended uncommitted
// keeps, the proposal, the conversation, the work branch and the agent's saved session. The API's `latest_draft`
// decides it the same way: the task's last run (a start that never reached Temporal skipped) is a planning run that
// ended without a commit, and its proposal was not discarded.

type Run = Schemas["RunOut"] | Schemas["RunDetail"];

const DISCARDED = "discarded";

/** Whether Discard deleted the run's draft: its `proposal` output says `discarded`. */
export function isDiscarded(run: Pick<Run, "outputs"> | undefined): boolean {
  return (run?.outputs ?? []).some(
    (output) => output.key === "proposal" && output.state === DISCARDED,
  );
}

/** The task's last run that counts: open, or one that started. */
export function lastRun<R extends Pick<Run, "status" | "started_at" | "created_at">>(
  runs: R[],
): R | undefined {
  return [...runs]
    .filter((run) => run.status !== "finished" || run.started_at)
    .sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at))[0];
}

/** Whether the run is a planning run that ended uncommitted and not discarded: it holds the task's draft. */
export function holdsDraft(run: Run | undefined): boolean {
  return (
    run?.trigger === "plan" &&
    run.status === "finished" &&
    run.outcome !== "succeeded" &&
    !isDiscarded(run)
  );
}

/** Whether the task holds a draft: its last run does (Open chat, Discard draft). */
export function hasDraft(task: { runs: Schemas["RunOut"][] }): boolean {
  return holdsDraft(lastRun(task.runs));
}

/** Whether the task's chat has started: its last run is a planning run still open, or it holds a draft. */
export function chatStarted(task: { runs: Schemas["RunOut"][] }): boolean {
  const last = lastRun(task.runs);
  return (last?.trigger === "plan" && last.status !== "finished") || holdsDraft(last);
}

/** The states of a task still to plan; a dropped one's session starts afresh. Past them, its session is a chat. */
const TO_PLAN: ReadonlySet<TaskStatusName> = new Set(["idea", "planning", "planned", "dropped"]);

/**
 * The label of the action that opens a task's chat (docs/spec/ui-tasks.md, Actions by state): Open chat once its chat
 * has started (`chatStarted`), Plan up to `Planned`, Chat once the task is past it (ready, held for a person, ...).
 */
export function planLabel(task: Schemas["TaskDetail"]): string {
  if (chatStarted(task)) return "Open chat";
  return TO_PLAN.has(taskStatus(task).state) ? "Plan" : "Chat";
}
