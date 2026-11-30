import type { Task } from "@/api/task-queries";
import {
  After,
  OtherLabels,
  Priority,
  TaskCell,
  TaskRunLink,
  TaskStateBadge,
} from "@/components/tasks/task-bits";
import { RunTotalsCell } from "@/components/tasks/task-totals";
import { LinkifiedText } from "@/components/linkified-text";
import { apiDate } from "@/lib/format";
import { taskHoldDetail } from "@/lib/holds";
import type { Optimistic } from "@/lib/optimistic-queue";
import type { Column } from "@/lib/table";
import { priorityRank } from "@/lib/tasks-search";

// The columns of the Tasks page's tables (`DataTable`), shared by the Queue and All tasks views: the whole row opens
// fact's page of the task (its key is the row link); its tracker icon and its last run work on their own. Starting a
// run or marking the task ready is on the task's page.

/** The tasks a queue's table shows after Next up, by lower-cased key (`@/lib/optimistic-queue`). */
export type Joined = ReadonlyMap<string, Optimistic<Task>>;

export function taskColumns(
  project: string,
  {
    position = false,
    why = false,
    labels = false,
    joined,
  }: { position?: boolean; why?: boolean; labels?: boolean; joined?: Joined | undefined } = {},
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
          {place(task) && <After project={project} keys={place(task)?.after ?? []} />}
        </div>
      ),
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
      id: "runs",
      header: "Runs",
      cell: (task) => <RunTotalsCell totals={task.totals} />,
      sort: (task) => task.totals?.runs ?? null,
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
  ];
  if (why) {
    columns.splice(2, 0, {
      id: "why",
      header: "Why",
      cell: (task) => (
        <span className="text-muted-foreground">
          <LinkifiedText text={taskHoldDetail(task) || "—"} project={project} />
        </span>
      ),
      className: "max-w-80",
    });
  }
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
