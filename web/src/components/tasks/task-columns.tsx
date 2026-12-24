import type { Task } from "@/api/task-queries";
import { OtherLabels, Priority, TaskCell } from "@/components/tasks/task-bits";
import { keyItem, runTotalsText } from "@/components/tasks/task-item-columns";
import { TaskItemTitle } from "@/components/tasks/task-item-title";
import { TaskStatusCell, TaskStatusItem } from "@/components/tasks/task-status";
import { RunTotalsCell } from "@/components/tasks/task-totals";
import type { Column } from "@/lib/table";
import { isHumanTask } from "@/lib/task-labels";

// The columns of the Tasks page's tables (`DataTable`), shared by the Queue and All tasks views: Task, Status (the
// UI's own words, `@/lib/task-status`), Priority, Type (its work type and complexity) and Runs (the task's totals).
// The whole row opens fact's page of the task (its key is the row link); its tracker icon, the run its status names
// and the tasks it waits on work on their own. On a narrow window each task is an item (`task-item-columns.tsx`), without its
// type. The rows come in the API's order: a page loaded is not the whole list, so no column sorts it. Starting a run or marking the task ready is on the task's page.

export function taskColumns(
  project: string,
  {
    position = false,
    labels = false,
  }: {
    /** Next up: each task's place, and the tasks an optimistic one comes after. */
    position?: boolean;
    labels?: boolean;
  } = {},
): Column<Task>[] {
  const after = (task: Task) => (position && isOptimistic(task) ? task.after : undefined);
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
      item: "title",
      itemCell: (task) => <TaskItemTitle project={project} task={task} />,
    },
    keyItem((task) => task),
    {
      id: "status",
      header: "Status",
      cell: (task) => <TaskStatusCell project={project} task={task} after={after(task)} />,
      item: 1,
      itemCell: (task) => <TaskStatusItem project={project} task={task} after={after(task)} />,
    },
    {
      id: "priority",
      header: "Priority",
      cell: (task) => <Priority task={task} />,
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
    },
    {
      id: "runs",
      header: "Runs",
      cell: (task) => <RunTotalsCell totals={task.totals} />,
      item: 4,
      itemCell: (task) => runTotalsText(task.totals),
    },
  ];
  if (position) {
    columns.unshift({
      id: "position",
      header: "#",
      cell: (task) =>
        isOptimistic(task) ? (
          <span className="font-mono">{task.optimistic_position}</span>
        ) : (
          <span className="font-mono font-bold">{task.position}</span>
        ),
      className: "w-10",
    });
  }
  return columns;
}

/** Whether the task joins Next up once the tasks before it finish (`TaskOut.optimistic_position`). */
export function isOptimistic(task: Task): boolean {
  return task.optimistic_position != null;
}
