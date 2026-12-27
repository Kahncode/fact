import type { Agent, ToolCall } from "@/lib/transcript";
import type { NoticeTask } from "@/lib/transcript-notices";

// The work a session started in the background (a command, a subagent, a monitor) and did not wait for. Its tool call
// returns at once, so that result says nothing of how it went: the harness's `background_task` notices do, one when
// it starts and one when it ends, each carrying the task as fields (`NoticeTask`). Their sentence is for people only.

export type BackgroundStatus = "running" | "done" | "failed" | "stopped" | "unfinished";

export interface BackgroundTask {
  id: string;
  taskType: "agent" | "command" | "monitor" | "task";
  title: string;
  /** `unfinished`: its step ended with no word of the task's end. */
  status: BackgroundStatus;
  startedAt: number | undefined;
  endedAt: number | undefined;
  /** The id of the call that started it, and that call once linked. */
  toolCallId: string | undefined;
  call?: ToolCall | undefined;
  /** A subagent's own transcript, once it did something. */
  agent?: Agent | undefined;
}

const STATUSES: Record<NoticeTask["taskStatus"], BackgroundStatus> = {
  started: "running",
  completed: "done",
  failed: "failed",
  stopped: "stopped",
};

/** Takes one notice's task into the session's tasks. */
export function noteTask(
  tasks: Map<string, BackgroundTask>,
  read: NoticeTask,
  at: number | undefined,
) {
  const known = tasks.get(read.taskId);
  const status = STATUSES[read.taskStatus];
  const ended = status !== "running";
  tasks.set(read.taskId, {
    id: read.taskId,
    taskType: read.taskType === "other" ? "task" : read.taskType,
    title: known?.title ?? read.description,
    status,
    startedAt: known ? known.startedAt : ended ? undefined : at,
    endedAt: ended ? at : undefined,
    toolCallId: read.toolCallId ?? known?.toolCallId,
  });
}

/**
 * Ties each task to the call that started it and to its subagent; a task still running once the step `ended` is
 * unfinished.
 */
export function linkTasks(
  tasks: Iterable<BackgroundTask>,
  calls: ReadonlyMap<string, ToolCall>,
  agents: ReadonlyMap<string, Agent>,
  ended: boolean,
): BackgroundTask[] {
  const listed = [...tasks];
  for (const task of listed) {
    const call = calls.get(task.toolCallId ?? "");
    if (call) {
      task.call = call;
      task.agent = agents.get(call.id);
      call.background = task;
    }
    if (ended && task.status === "running") task.status = "unfinished";
  }
  return listed;
}

/** How long it ran, or has run by `now`; undefined without its start. */
export function taskSeconds(task: BackgroundTask, now: Date): number | undefined {
  if (task.startedAt === undefined) return undefined;
  const end = task.endedAt ?? (task.status === "running" ? now.getTime() : undefined);
  return end === undefined ? undefined : (end - task.startedAt) / 1000;
}

/** `2 agents and 1 command`. */
export function countTasks(tasks: readonly BackgroundTask[]): string {
  const counts = new Map<string, number>();
  for (const task of tasks) {
    counts.set(task.taskType, (counts.get(task.taskType) ?? 0) + 1);
  }
  const parts = [...counts].map(([word, n]) => `${String(n)} ${word}${n === 1 ? "" : "s"}`);
  return [parts.slice(0, -1).join(", "), parts.at(-1)].filter(Boolean).join(" and ");
}
