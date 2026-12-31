import { useInfiniteQuery, useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import {
  loadedTasks,
  queueQuery,
  taskPagesQuery,
  type QueueGroup,
  type TaskPages,
} from "@/api/task-list-queries";
import type { Task } from "@/api/task-queries";
import { DataTable } from "@/components/data-table";
import { Icon } from "@/components/icons";
import { LoadMore } from "@/components/load-more";
import { Empty, ErrorState, Loading } from "@/components/states";
import { isOptimistic, taskColumns } from "@/components/tasks/task-columns";
import { Group } from "@/components/tasks/queue-group";
import { TasksHeld } from "@/components/tasks/tasks-held";
import { Tooltip, TooltipTarget } from "@/components/ui/tooltip";
import { HOLD_LABELS } from "@/lib/holds";
import type { IconName } from "@/lib/icons";
import { useReadingTasksContext } from "@/lib/reading-tasks";

// The Tasks tab's Queue view (docs/spec/ui-tasks.md, Queue: Tasks): the whole queue, what
// comes next, without filters (All tasks searches and filters). The API counts its groups and gives each one's tasks a
// page at a time as you scroll, from fact's copy of the project's open tasks (the task mirror) and the scheduler's own
// preview: running, paused, next up in start order (then the tasks that would join it, optimistically, then the ready tasks
// past the ones the preview reads, unnumbered) and held (`tasks-held.tsx`). An idea (`fact:idea`), a planned task not
// marked ready and a scheduled task between fires are in no group: All tasks lists them.
// A whole row opens fact's page of the task. What holds the whole project (paused, an incompatible fact, a factory problem) is
// said once, pointing at the project's banner (Project problems), not on each row.

/** A group's tasks, a page at a time. */
function GroupTasks({
  label,
  project,
  pages,
  position = false,
}: {
  label: string;
  project: string;
  pages: TaskPages;
  position?: boolean;
}) {
  if (pages.isPending) return <Loading label="Loading the tasks…" />;
  if (!pages.data) {
    return (
      <ErrorState
        message="Could not load the tasks"
        error={pages.error}
        onRetry={() => void pages.refetch()}
      />
    );
  }
  return (
    <>
      <DataTable
        label={label}
        columns={taskColumns(project, { position })}
        rows={loadedTasks(pages.data)}
        rowKey={(task) => task.key}
        rowProps={(task) => rowOf(task, position)}
        linked
        minWidth="min-w-[56rem]"
      />
      <LoadMore pages={pages} />
    </>
  );
}

function rowOf(task: Task, position: boolean) {
  const optimistic = position && isOptimistic(task);
  return {
    "data-task": task.key,
    "data-optimistic": optimistic ? "true" : undefined,
    className: optimistic ? "text-muted-foreground" : undefined,
  };
}

const OPTIMISTIC_NOTE =
  "Optimistic: assumes each task it waits on finishes and merges first. The scheduler decides when it gets there.";

/**
 * Says once that what holds every task of the project is the banner's (docs/spec/project-problems.md, Project
 * problems): its most severe problem, with its fix, at the top of the page.
 */
function ProjectHoldNote({ hold }: { hold: Schemas["Hold"] }) {
  return (
    <p role="status" className="text-sm text-muted-foreground">
      The project's tasks are held: {HOLD_LABELS[hold].toLowerCase()}. The banner at the top of the
      page says why.
    </p>
  );
}

/** What starts next, in the scheduler's order; nothing when no task is ready. */
function NextUp({
  project,
  count,
  optimistic,
}: {
  project: string;
  count: number;
  optimistic: number;
}) {
  const pages = useInfiniteQuery({
    ...taskPagesQuery(project, { queue_group: "next" }),
    enabled: count + optimistic > 0,
  });
  if (count + optimistic === 0) return null;
  const extra = optimistic > 0 && (
    <>
      <span className="font-mono text-sm text-muted-foreground">+{optimistic}</span>
      <Tooltip content={OPTIMISTIC_NOTE}>
        <TooltipTarget label={OPTIMISTIC_NOTE}>
          <Icon name="info" className="text-ink-muted" />
        </TooltipTarget>
      </Tooltip>
    </>
  );
  return (
    <Group title="Next up" icon="queue" count={count} extra={extra}>
      <GroupTasks label="Next up" project={project} pages={pages} position />
    </Group>
  );
}

/** What runs, waits at a gate for a person or is paused; nothing when no task does. */
function Going({
  project,
  title,
  icon,
  group,
  count,
}: {
  project: string;
  title: string;
  icon: IconName;
  group: QueueGroup;
  count: number;
}) {
  const pages = useInfiniteQuery({
    ...taskPagesQuery(project, { queue_group: group }),
    enabled: count > 0,
  });
  if (count === 0) return null;
  return (
    <Group title={title} icon={icon} count={count}>
      <GroupTasks label={title} project={project} pages={pages} />
    </Group>
  );
}

function Queue({ project, queue }: { project: string; queue: Schemas["QueueSummary"] }) {
  const counts = new Map(queue.groups.map(({ group, count }) => [group, count]));
  const of = (group: QueueGroup) => counts.get(group) ?? 0;
  return (
    <>
      {queue.hold && <ProjectHoldNote hold={queue.hold} />}
      {/* a run waiting at a gate asks something of a person: it is not running */}
      <Going project={project} title="Needs you" icon="gate" group="asking" count={of("asking")} />
      <Going project={project} title="Running" icon="runs" group="running" count={of("running")} />
      <Going project={project} title="Paused" icon="held" group="paused" count={of("paused")} />
      <NextUp project={project} count={of("next")} optimistic={queue.optimistic} />
      <TasksHeld project={project} counts={counts} />
      {queue.groups.every(({ count }) => count === 0) && queue.optimistic === 0 && (
        <Empty title="The queue is empty" sketch="ticked" size="page">
          What&apos;s next?
        </Empty>
      )}
    </>
  );
}

/** The Queue view: every open task of the project, where it stands in the queue. */
export function TasksQueue({ project }: { project: string }) {
  const queue = useQuery(queueQuery(project));
  const reading = useReadingTasksContext();
  return (
    <div className="flex flex-col gap-6">
      {queue.isPending && <Loading label="Loading the tasks…" />}
      {queue.isError && (
        <ErrorState
          message="Could not load the tasks"
          error={queue.error}
          onRetry={() => void queue.refetch()}
        />
      )}
      {queue.data?.open_tasks === 0 && !reading && (
        <Empty title="No open tasks" sketch="ticked" size="page">
          What&apos;s next?
        </Empty>
      )}
      {queue.data && queue.data.open_tasks > 0 && <Queue project={project} queue={queue.data} />}
    </div>
  );
}
