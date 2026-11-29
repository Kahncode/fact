import type { Schemas } from "@/api/client";
import { taskHold } from "@/lib/holds";
import { priorityRank } from "@/lib/tasks-search";

// The optimistic queue (the Tasks page's Next up): after the tasks the scheduler would start now, the tasks that would
// become startable as the queue runs, assuming each task they wait on finishes and merges first. Computed in the page
// from the list the API gives (`queue`, `hold`, `blocked_by`, `effective_priority`), never by the scheduler.
//
// A task joins when only tasks it waits on hold it, and each of those is running, in Next up, already joined, or done
// (a task not done is in `blocked_by`, so one not there is done). A task held for a person, by the failure cap or by a
// parent not marked ready never joins, nor does one waiting on a task outside the queue that is not done. A paused
// project holds every ready task `paused`, hiding why else it would wait: such a task joins as the others do, as the
// queue would run once the project resumes (the page says why nothing starts now).

export type QueueTask = Pick<
  Schemas["TaskOut"],
  | "key"
  | "id"
  | "queue"
  | "hold"
  | "task_hold"
  | "state"
  | "labels"
  | "blocked_by"
  | "effective_priority"
  | "priority"
>;

export interface Optimistic<T extends QueueTask> {
  task: T;
  /** Its place, continuing the numbering of Next up. */
  position: number;
  /** The tasks it waits on, as `blocked_by` names them: it comes after each. */
  after: string[];
}

const NEEDS_HUMAN = "fact:needs-human";

function needsHuman(task: QueueTask): boolean {
  return (
    task.state === "needs_human" || task.labels.some((label) => label.toLowerCase() === NEEDS_HUMAN)
  );
}

/** Held only by what the queue may clear: tasks it waits on, or its paused project. */
function mayJoin(task: QueueTask): boolean {
  return (
    task.queue === "held" &&
    (taskHold(task) === "dependency" || taskHold(task) === "paused") &&
    !needsHuman(task)
  );
}

const MILESTONE_ID = /^M(\d+)-(\d+)$/;
const LAST = 2 ** 30;

/** The scheduler's order (`fact.core.scheduler.start_order`) without the depth the list does not carry. */
function startOrder(task: QueueTask): [number, number, number, string] {
  const milestone = MILESTONE_ID.exec(task.id);
  const [major, minor] = milestone
    ? [Number(milestone[1]), Number(milestone[2])]
    : [LAST, /^\d+$/.test(task.id) ? Number(task.id) : LAST];
  return [priorityRank(task.effective_priority ?? task.priority), major, minor, task.id];
}

function before(a: QueueTask, b: QueueTask): number {
  const [x, y] = [startOrder(a), startOrder(b)];
  for (let at = 0; at < 3; at += 1) {
    const diff = (x[at] as number) - (y[at] as number);
    if (diff !== 0) return diff;
  }
  return x[3].localeCompare(y[3]);
}

/** The tasks that join the queue after Next up, in the order they would start, each after what it waits on. */
export function optimisticQueue<T extends QueueTask>(tasks: readonly T[]): Optimistic<T>[] {
  const settled = new Set(
    tasks
      .filter((task) => task.queue === "running" || task.queue === "next")
      .map((task) => task.key.toLowerCase()),
  );
  let position = tasks.filter((task) => task.queue === "next").length;
  let waiting = tasks.filter(mayJoin);
  const joined: Optimistic<T>[] = [];
  for (;;) {
    const free = waiting.filter((task) =>
      task.blocked_by.every((key) => settled.has(key.toLowerCase())),
    );
    const first = free.sort(before)[0];
    if (!first) return joined;
    position += 1;
    joined.push({ task: first, position, after: [...first.blocked_by] });
    settled.add(first.key.toLowerCase());
    waiting = waiting.filter((task) => task !== first);
  }
}
