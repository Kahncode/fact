import type { Agent, ToolCall } from "@/lib/transcript";

// The work a session started in the background (a command, a subagent, a monitor) and did not wait for. Its tool call
// returns at once, so that result says nothing of how it went: the harness's `background_task` notices do, one when
// it starts and one when it ends. They carry the task's id and status only in their sentence (`_task_text` of
// `fact.harness.claude_code.notices`), so `readTask` is the one place that reads it; a sentence it does not read
// stays a plain notice.

export type BackgroundStatus = "running" | "done" | "failed" | "stopped" | "unfinished";

export interface BackgroundTask {
  id: string;
  taskType: "agent" | "command" | "monitor" | "task";
  title: string;
  /** `unfinished`: its step ended with no word of the task's end. */
  status: BackgroundStatus;
  startedAt: number | undefined;
  endedAt: number | undefined;
  /** The call that started it, once its result named the task. */
  call?: ToolCall | undefined;
  /** A subagent's own transcript, once it did something. */
  agent?: Agent | undefined;
}

const SENTENCE = /^Background task (\w+)(?:: ([\s\S]*?))? \(task ([\w-]+)\)$/;
const ENDS: Record<string, BackgroundStatus> = {
  completed: "done",
  finished: "done",
  failed: "failed",
};

/** A `background_task` notice's sentence read: the task, what it is and where it stands. */
function readTask(
  text: string,
): { id: string; title: string; status: BackgroundStatus } | undefined {
  const [, word, title, id] = SENTENCE.exec(text) ?? [];
  if (!word || !id) return undefined;
  return {
    id,
    title: title ?? "",
    status: word === "started" ? "running" : (ENDS[word] ?? "stopped"),
  };
}

/** Takes one notice into the session's tasks. */
export function noteTask(tasks: Map<string, BackgroundTask>, text: string, at: number | undefined) {
  const read = readTask(text);
  if (!read) return;
  const known = tasks.get(read.id);
  const ended = read.status !== "running";
  tasks.set(read.id, {
    id: read.id,
    taskType: known?.taskType ?? "task",
    title: known?.title ?? read.title,
    status: read.status,
    startedAt: known ? known.startedAt : ended ? undefined : at,
    endedAt: ended ? at : undefined,
  });
}

const TASK_TYPES: Record<string, BackgroundTask["taskType"]> = {
  Agent: "agent",
  Task: "agent",
  Monitor: "monitor",
  Bash: "command",
};

/**
 * Ties each task to the call that started it, the first whose result names its id, and to its subagent; a task still
 * running once the step `ended` is unfinished.
 */
export function linkTasks(
  tasks: Iterable<BackgroundTask>,
  calls: Iterable<ToolCall>,
  agents: ReadonlyMap<string, Agent>,
  ended: boolean,
): BackgroundTask[] {
  const listed = [...tasks];
  const unlinked = new Set(listed);
  for (const call of calls) {
    if (unlinked.size === 0) break;
    for (const task of unlinked) {
      if (!call.result?.text.includes(task.id)) continue;
      task.call = call;
      task.agent = agents.get(call.id);
      task.taskType = TASK_TYPES[call.name] ?? "task";
      call.background = task;
      unlinked.delete(task);
    }
  }
  if (ended) for (const task of listed) if (task.status === "running") task.status = "unfinished";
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
