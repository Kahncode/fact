import type { Task } from "@/api/task-queries";
import { OtherLabels, Priority, TaskCell } from "@/components/tasks/task-bits";
import { keyItem, runTotalsText } from "@/components/tasks/task-item-columns";
import { TaskItemTitle } from "@/components/tasks/task-item-title";
import { TaskStatusCell, TaskStatusItem, type TaskIndex } from "@/components/tasks/task-status";
import { RunTotalsCell } from "@/components/tasks/task-totals";
import type { Optimistic } from "@/lib/optimistic-queue";
import type { Column } from "@/lib/table";
import { isHumanTask, shownType } from "@/lib/task-labels";
import { priorityRank } from "@/lib/tasks-search";
import { taskStatus } from "@/lib/task-status";

// The columns of the Tasks page's tables (`DataTable`), shared by the Queue and All tasks views: Task, Status (the
// UI's own words, `@/lib/task-status`), Priority, Type (its work type and complexity) and Runs (the task's totals).
// The whole row opens fact's page of the task (its key is the row link); its tracker icon, the run its status names
// and the tasks it waits on work on their own. On a narrow window each task is an item (`task-item-columns.tsx`), without its
// type. Starting a run or marking the task ready is on the task's page.

/** The tasks a queue's table shows after Next up, by lower-cased key (`@/lib/optimistic-queue`). */
export type Joined = ReadonlyMap<string, Optimistic<Task>>;

export function taskColumns(
  project: string,
  {
    position = false,
    labels = false,
    joined,
    index,
  }: {
    position?: boolean;
    labels?: boolean;
    joined?: Joined | undefined;
    /** Every task of the list, for the dots of the tasks one waits on. */
    index?: TaskIndex | undefined;
  } = {},
): Column<Task>[] {
  const place = (task: Task) => joined?.get(task.key.toLowerCase());
  const columns: Column<Task>[] = [
    {
      id: "task",
      header: "Task",
      cell: (task) => (
        <div className="flex flex-col gap-0.5">
          <TaskCell project={project} task={task} />
          {labels && <OtherLabels labels={task.labels} />}
        </div>
      ),
      sort: (task) => task.title.toLowerCase(),
      item: "title",
      itemCell: (task) => <TaskItemTitle project={project} task={task} />,
    },
    keyItem((task) => task),
    {
      id: "status",
      header: "Status",
      cell: (task) => (
        <TaskStatusCell project={project} task={task} after={place(task)?.after} index={index} />
      ),
      sort: (task) => taskStatus(task, place(task)?.after).label,
      item: 1,
      itemCell: (task) => (
        <TaskStatusItem project={project} task={task} after={place(task)?.after} index={index} />
      ),
    },
    {
      id: "priority",
      header: "Priority",
      cell: (task) => <Priority task={task} />,
      sort: (task) => priorityRank(task.effective_priority ?? task.priority),
      item: 3,
    },
    {
      id: "type",
      header: "Type",
      cell: (task) => (
        <span className="whitespace-nowrap text-muted-foreground">
          {isHumanTask(task) ? "human" : `${task.type} · ${task.complexity}`}
        </span>
      ),
      sort: (task) => `${shownType(task)} ${task.complexity}`,
    },
    {
      id: "runs",
      header: "Runs",
      cell: (task) => <RunTotalsCell totals={task.totals} />,
      sort: (task) => (task.totals?.runs ? Number(task.totals.cost_usd) : null), // by cost
      item: 4,
      itemCell: (task) => runTotalsText(task.totals),
    },
  ];
  if (position) {
    columns.unshift({
      id: "position",
      header: "#",
      cell: (task) => {
        const optimistic = place(task);
        return optimistic ? (
          <span className="font-mono">{optimistic.position}</span>
        ) : (
          <span className="font-mono font-bold">{task.position}</span>
        );
      },
      sort: (task) => place(task)?.position ?? task.position,
      className: "w-10",
    });
  }
  return columns;
}

/** The list's tasks by lower-cased key. */
export function indexTasks(tasks: readonly Task[]): TaskIndex {
  return new Map(tasks.map((task) => [task.key.toLowerCase(), task]));
}
