import type { Task } from "@/api/task-queries";
import { TaskActions } from "@/components/tasks/task-actions";
import { Priority, TaskCell, TaskRunLink, TaskStateBadge } from "@/components/tasks/task-bits";
import { apiDate } from "@/lib/format";
import type { Column } from "@/lib/table";
import { priorityRank } from "@/lib/tasks-search";

// The columns of the Tasks page's tables (`DataTable`): the whole row opens fact's page of the task (its key is the
// row link); its tracker icon, its last run and its actions work on their own.

export function taskColumns(
  project: string,
  { position = false, why = false }: { position?: boolean; why?: boolean } = {},
): Column<Task>[] {
  const columns: Column<Task>[] = [
    {
      id: "task",
      header: "Task",
      cell: (task) => <TaskCell project={project} task={task} />,
      sort: (task) => task.title.toLowerCase(),
    },
    {
      id: "state",
      header: "State",
      cell: (task) => <TaskStateBadge state={task.state} />,
      sort: (task) => task.state,
    },
    { id: "type", header: "Type", cell: (task) => task.type, sort: (task) => task.type },
    {
      id: "complexity",
      header: "Complexity",
      cell: (task) => task.complexity,
      sort: (task) => task.complexity,
    },
    {
      id: "priority",
      header: "Priority",
      cell: (task) => <Priority task={task} />,
      sort: (task) => priorityRank(task.effective_priority ?? task.priority),
    },
    {
      id: "last_run",
      header: "Last run",
      cell: (task) =>
        task.last_run ? (
          <TaskRunLink project={project} run={task.last_run} />
        ) : (
          <span className="text-muted-foreground">—</span>
        ),
      sort: (task) => (task.last_run ? apiDate(task.last_run.created_at).getTime() : null),
    },
    {
      id: "actions",
      header: "Actions",
      cell: (task) => <TaskActions project={project} task={task} />,
    },
  ];
  if (why) {
    columns.splice(2, 0, {
      id: "why",
      header: "Why",
      cell: (task) => <span className="text-muted-foreground">{task.hold_detail || "—"}</span>,
      className: "max-w-80",
    });
  }
  if (position) {
    columns.unshift({
      id: "position",
      header: "#",
      cell: (task) => <span className="font-mono font-bold">{task.position}</span>,
      sort: (task) => task.position,
      className: "w-10",
    });
  }
  return columns;
}
