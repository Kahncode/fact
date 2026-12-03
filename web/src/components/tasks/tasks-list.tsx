import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useMemo, type ReactNode } from "react";

import { tasksQuery, type Task } from "@/api/task-queries";
import { DataTable } from "@/components/data-table";
import { Icon } from "@/components/icons";
import { Empty, ErrorState, Loading } from "@/components/states";
import { indexTasks, taskColumns, type Joined } from "@/components/tasks/task-columns";
import type { TaskIndex } from "@/components/tasks/task-status";
import { Callout } from "@/components/ui/callout";
import { Heading, HeadingCount } from "@/components/ui/heading";
import { Tooltip, TooltipTarget } from "@/components/ui/tooltip";
import type { IconName } from "@/lib/icons";
import { optimisticQueue } from "@/lib/optimistic-queue";
import { HELD_GROUPS, heldGroup } from "@/lib/task-status";

// The Tasks tab's Queue view (docs/spec/11-ui-and-notifications.md, Pages, refined: Tasks): the whole queue, what
// comes next, without filters (All tasks searches and filters). It lists fact's copy of the project's open tasks (the
// task mirror), each placed in the queue by the API from the scheduler's own preview: running, next up in start
// order, held (one table, a heading row per what holds the task itself), the planned tasks not marked ready, and the
// ideas (`fact:idea`), which need a planning session.
// A whole row opens fact's page of the task. What holds the whole project (paused, an incompatible fact, a factory problem) is
// said once, in a banner, not on each row.

function Group({
  title,
  icon,
  count,
  extra,
  children,
}: {
  title: string;
  icon: IconName;
  count: number;
  /** Shown after the count. */
  extra?: ReactNode;
  children: ReactNode;
}) {
  return (
    <section aria-label={title} className="flex flex-col gap-2">
      <Heading level="section" className="flex items-center gap-2">
        <Icon name={icon} className="text-ink-muted" />
        {title}
        <HeadingCount value={count} />
        {extra}
      </Heading>
      {children}
    </section>
  );
}

function Table({
  label,
  project,
  tasks,
  index,
  position = false,
  joined,
  grouped = false,
}: {
  label: string;
  project: string;
  tasks: readonly Task[];
  index: TaskIndex;
  position?: boolean;
  joined?: Joined | undefined;
  /** Held tasks: a heading row per what holds them. */
  grouped?: boolean;
}) {
  return (
    <DataTable
      label={label}
      columns={taskColumns(project, { position, joined, index })}
      {...(grouped && { group: heldGroup, groups: HELD_GROUPS })}
      rows={tasks}
      rowKey={(task) => task.key}
      rowProps={(task) => {
        const optimistic = joined?.has(task.key.toLowerCase());
        return {
          "data-task": task.key,
          "data-optimistic": optimistic ? "true" : undefined,
          className: optimistic ? "text-muted-foreground" : undefined,
        };
      }}
      linked
      minWidth="min-w-[56rem]"
    />
  );
}

function Held({
  project,
  tasks,
  index,
}: {
  project: string;
  tasks: readonly Task[];
  index: TaskIndex;
}) {
  return (
    <Group title="Held" icon="held" count={tasks.length}>
      <Table label="Held" project={project} tasks={tasks} index={index} grouped />
    </Group>
  );
}

function NotReady({
  title,
  icon,
  project,
  tasks,
  index,
}: {
  title: string;
  icon: IconName;
  project: string;
  tasks: readonly Task[];
  index: TaskIndex;
}) {
  return (
    <Group title={title} icon={icon} count={tasks.length}>
      <Table label={title} project={project} tasks={tasks} index={index} />
    </Group>
  );
}

const OPTIMISTIC_NOTE =
  "Optimistic: assumes each task it waits on finishes and merges first. The scheduler decides when it gets there.";

/**
 * Says once what holds every task of the project: a factory problem, whose card is on Home (no change in the project
 * fixes it), or a fact version that cannot run it (a paused one has its own).
 */
function IncompatibleBanner({ tasks }: { tasks: readonly Task[] }) {
  if (tasks.some((task) => task.hold === "factory")) {
    return (
      <Callout tone="error" role="status">
        Its tasks are held by a factory problem: see{" "}
        <Link to="/" className="font-medium underline">
          Home
        </Link>
        .
      </Callout>
    );
  }
  if (!tasks.some((task) => task.hold === "incompatible")) return null;
  return (
    <Callout tone="error" role="status">
      This version of fact cannot run the project: the fact range its{" "}
      <code>.fact/project.yaml</code> declares leaves it out. Its tasks wait until a fact version in
      that range runs it.
    </Callout>
  );
}

function NextUp({
  project,
  next,
  joined,
  index,
}: {
  project: string;
  next: readonly Task[];
  joined: Joined;
  index: TaskIndex;
}) {
  const later = [...joined.values()].map((entry) => entry.task);
  const extra = later.length > 0 && (
    <>
      <span className="font-mono text-sm text-muted-foreground">+{later.length}</span>
      <Tooltip content={OPTIMISTIC_NOTE}>
        <TooltipTarget label={OPTIMISTIC_NOTE}>
          <Icon name="info" className="text-ink-muted" />
        </TooltipTarget>
      </Tooltip>
    </>
  );
  return (
    <Group title="Next up" icon="queue" count={next.length} extra={extra}>
      {next.length + later.length > 0 ? (
        <Table
          label="Next up"
          project={project}
          tasks={[...next, ...later]}
          index={index}
          position
          joined={joined}
        />
      ) : (
        <p className="text-sm text-muted-foreground">No task is ready.</p>
      )}
    </Group>
  );
}

function Queue({ project, tasks }: { project: string; tasks: readonly Task[] }) {
  const joined: Joined = useMemo(
    () => new Map(optimisticQueue(tasks).map((entry) => [entry.task.key.toLowerCase(), entry])),
    [tasks],
  );
  const index = useMemo(() => indexTasks(tasks), [tasks]);
  const of = (queue: NonNullable<Task["queue"]>) => tasks.filter((task) => task.queue === queue);
  const [open, next] = [of("running"), of("next")];
  const ideas = of("not_ready").filter((task) => task.state === "idea");
  const planned = of("not_ready").filter((task) => task.state !== "idea");
  // a run waiting at a gate asks something of a person: it is not running
  const asking = open.filter((task) => task.last_run?.waiting_for === "gate");
  const running = open.filter((task) => task.last_run?.waiting_for !== "gate");
  // a task that joins the queue shows there, not again among the held
  const held = of("held").filter((task) => !joined.has(task.key.toLowerCase()));
  return (
    <>
      <IncompatibleBanner tasks={tasks} />
      {asking.length > 0 && (
        <Group title="Needs you" icon="gate" count={asking.length}>
          <Table label="Needs you" project={project} tasks={asking} index={index} />
        </Group>
      )}
      {running.length > 0 && (
        <Group title="Running" icon="runs" count={running.length}>
          <Table label="Running" project={project} tasks={running} index={index} />
        </Group>
      )}
      <NextUp project={project} next={next} joined={joined} index={index} />
      {held.length > 0 && <Held project={project} tasks={held} index={index} />}
      {planned.length > 0 && (
        <NotReady title="Planned" icon="planned" project={project} tasks={planned} index={index} />
      )}
      {ideas.length > 0 && (
        <NotReady title="Ideas" icon="idea" project={project} tasks={ideas} index={index} />
      )}
    </>
  );
}

/** The Queue view: every open task of the project, where it stands in the queue. */
export function TasksQueue({ project }: { project: string }) {
  const tasks = useQuery(tasksQuery(project));
  return (
    <div className="flex flex-col gap-6">
      {tasks.isPending && <Loading label="Loading the tasks…" />}
      {tasks.isError && (
        <ErrorState message="Could not load the tasks." onRetry={() => void tasks.refetch()} />
      )}
      {tasks.data?.length === 0 && <Empty title="No open tasks" sketch="ticked" />}
      {tasks.data && tasks.data.length > 0 && <Queue project={project} tasks={tasks.data} />}
    </div>
  );
}
