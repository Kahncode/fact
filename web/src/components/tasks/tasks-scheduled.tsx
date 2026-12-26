import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import { scheduledTasksQuery } from "@/api/task-list-queries";
import type { Task } from "@/api/task-queries";
import { DataTable } from "@/components/data-table";
import { RelativeTime } from "@/components/relative-time";
import { Empty, ErrorState, Loading } from "@/components/states";
import { TaskCell } from "@/components/tasks/task-bits";
import { fieldItems, keyItem } from "@/components/tasks/task-item-columns";
import { TaskItemTitle } from "@/components/tasks/task-item-title";
import { TaskStatusCell, TaskStatusItem } from "@/components/tasks/task-status";
import { Cron, NextFire, type Schedule } from "@/components/tasks/task-schedule";
import { describeCron } from "@/lib/cron";
import { apiDate } from "@/lib/format";
import { useReadingTasksContext } from "@/lib/reading-tasks";
import { OUTCOME_LABELS } from "@/lib/run-status";
import type { Column } from "@/lib/table";
import { isScheduleOff } from "@/lib/task-status";

// The Tasks tab's Scheduled view (docs/spec/ui-tasks.md, Tasks; docs/spec/scheduled-tasks.md, Scheduled tasks):
// the project's scheduled tasks (`TaskOut.schedule`), soonest fire first, in the table style of the other views:
// Task, Cron (UTC), Next fire (read from its Temporal Schedule, else computed from the cron), Last run (its outcome,
// and when) and Status (the task's one state, as the Tasks page shows it: Running while a run goes, Ready with its
// place in the queue while due, what holds it, Ready or Planned (switched off) between fires). Running tasks come first, then due ones, then the rest by their next fire. Schedules
// are code: they change through PRs to `.fact/schedules/`, never here.

type Scheduled = Task & { schedule: Schedule };

function isScheduled(task: Task): task is Scheduled {
  return Boolean(task.schedule);
}

function fireTime(task: Scheduled): number {
  return task.schedule.next_fire ? apiDate(task.schedule.next_fire).getTime() : Infinity;
}

function LastRun({ project, task }: { project: string; task: Task }) {
  const run = task.last_run;
  if (!run) return <span className="text-muted-foreground">Never ran</span>;
  const words =
    run.status === "finished"
      ? run.outcome
        ? (OUTCOME_LABELS[run.outcome] ?? run.outcome)
        : "Ended"
      : "Started"; // what it does meanwhile is the Status column's
  return (
    <span className="flex flex-col gap-0.5 text-sm">
      <Link
        to="/projects/$project/runs/$runId"
        params={{ project, runId: run.id }}
        className="whitespace-nowrap hover:underline"
      >
        {words}
      </Link>
      <span className="text-xs text-muted-foreground">
        <RelativeTime value={run.created_at} />
      </span>
    </span>
  );
}

function Next({ task }: { task: Scheduled }) {
  if (task.queue === "running") return <span className="text-muted-foreground">Running now</span>;
  if (task.queue === "next") return <span className="text-muted-foreground">Due now</span>;
  return <NextFire schedule={task.schedule} />;
}

/** The last run on an item's line: "last run failed"; nothing while one goes, as the status says it. */
function LastRunItem({ project, task }: { project: string; task: Task }) {
  const run = task.last_run;
  if (!run) return "never ran";
  if (run.status !== "finished") return null;
  const words = run.outcome ? (OUTCOME_LABELS[run.outcome] ?? run.outcome) : "Ended";
  return (
    <Link
      to="/projects/$project/runs/$runId"
      params={{ project, runId: run.id }}
      className="hover:underline"
    >
      last run {words.toLowerCase()}
    </Link>
  );
}

/** Its next fire on an item's line; nothing while a run goes, as the status says it. */
function NextItem({ task }: { task: Scheduled }) {
  if (task.queue === "running") return null;
  if (task.queue === "next") return "due now";
  if (isScheduleOff(task)) return "off";
  if (!task.schedule.next_fire) return null;
  return (
    <span className="inline-flex gap-1">
      next <NextFire schedule={task.schedule} />
    </span>
  );
}

/** Running first, then due, then the rest by their next fire. */
function rank(task: Scheduled): number {
  if (task.queue === "running") return 0;
  return task.queue === "next" ? 1 : 2;
}

function columns(project: string): Column<Scheduled>[] {
  return [
    {
      id: "task",
      header: "Task",
      cell: (task) => <TaskCell project={project} task={task} />,
      sort: (task) => task.title.toLowerCase(),
      item: "title",
      itemCell: (task) => <TaskItemTitle project={project} task={task} />,
    },
    keyItem((task) => task),
    ...fieldItems<Scheduled>((task) => task),
    {
      id: "cron",
      header: "Cron",
      cell: (task) => <Cron cron={task.schedule.cron} />,
      sort: (task) => task.schedule.cron,
      item: 5,
      itemCell: ({ schedule: { cron } }) => `${describeCron(cron) ?? cron} (UTC)`,
    },
    {
      id: "next",
      header: "Next fire",
      cell: (task) => <Next task={task} />,
      sort: fireTime,
      item: 4,
      itemCell: (task) => <NextItem task={task} />,
    },
    {
      id: "last",
      header: "Last run",
      cell: (task) => <LastRun project={project} task={task} />,
      sort: (task) => (task.last_run ? apiDate(task.last_run.created_at).getTime() : null),
      item: 6,
      itemCell: (task) => <LastRunItem project={project} task={task} />,
    },
    {
      id: "status",
      header: "Status",
      cell: (task) => <TaskStatusCell project={project} task={task} />,
      sort: rank,
      item: 1,
      itemCell: (task) => <TaskStatusItem project={project} task={task} />,
    },
  ];
}

export function ScheduledTasks({ project }: { project: string }) {
  const tasks = useQuery(scheduledTasksQuery(project));
  const reading = useReadingTasksContext();
  const scheduled = (tasks.data ?? [])
    .filter(isScheduled)
    .sort((a, b) => rank(a) - rank(b) || fireTime(a) - fireTime(b));
  return (
    <div className="flex flex-col gap-3">
      {tasks.isPending && <Loading label="Loading the scheduled tasks…" />}
      {tasks.isError && (
        <ErrorState
          message="Could not load the scheduled tasks"
          error={tasks.error}
          onRetry={() => void tasks.refetch()}
        />
      )}
      {tasks.data && scheduled.length === 0 && !reading && (
        <Empty title="No scheduled tasks" sketch="clock" size="page">
          Snoozing.
        </Empty>
      )}
      {scheduled.length > 0 && (
        <DataTable
          label="Scheduled tasks"
          columns={columns(project)}
          rows={scheduled}
          rowKey={(task) => task.key}
          rowProps={(task) => ({ "data-task": task.key })}
          linked
          minWidth="min-w-[48rem]"
        />
      )}
    </div>
  );
}
