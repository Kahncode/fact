import { useQuery } from "@tanstack/react-query";
import { useMemo, type ReactNode } from "react";

import { tasksQuery, type Task } from "@/api/task-queries";
import { DataTable } from "@/components/data-table";
import { Icon } from "@/components/icons";
import { Empty, ErrorState, Loading } from "@/components/states";
import { taskColumns, type Joined } from "@/components/tasks/task-columns";
import { Tooltip, TooltipTarget } from "@/components/ui/tooltip";
import { HOLD_LABELS, HOLD_ORDER, taskHold } from "@/lib/holds";
import type { IconName } from "@/lib/icons";
import { optimisticQueue } from "@/lib/optimistic-queue";

// The Tasks tab's Queue view (docs/spec/11-ui-and-notifications.md, Pages, refined: Tasks): the whole queue, what
// comes next, without filters (All tasks searches and filters). It lists fact's copy of the project's open tasks (the
// task mirror), each placed in the queue by the API from the scheduler's own preview: running now, next up in start
// order, held (grouped by what holds the task itself), and the planned tasks not marked ready, folded. A whole row
// opens fact's page of the task.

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
      <h2 className="flex items-center gap-2 text-lg font-semibold">
        <Icon name={icon} className="text-ink-muted" />
        {title}
        <span className="font-mono text-sm font-bold text-muted-foreground">{count}</span>
        {extra}
      </h2>
      {children}
    </section>
  );
}

function Table({
  label,
  project,
  tasks,
  position = false,
  why = false,
  joined,
}: {
  label: string;
  project: string;
  tasks: readonly Task[];
  position?: boolean;
  why?: boolean;
  joined?: Joined | undefined;
}) {
  return (
    <DataTable
      label={label}
      columns={taskColumns(project, { position, why, joined })}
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

function Held({ project, tasks }: { project: string; tasks: readonly Task[] }) {
  const groups = [...HOLD_ORDER, null].flatMap((hold) => {
    const held = tasks.filter((task) => taskHold(task) === hold);
    return held.length > 0 ? [{ hold, held }] : [];
  });
  return (
    <Group title="Held" icon="held" count={tasks.length}>
      {groups.map(({ hold, held }) => {
        const title = hold ? HOLD_LABELS[hold] : "Not offered by the scheduler";
        return (
          <div key={hold ?? "none"} className="flex flex-col gap-1">
            <h3 className="font-sans text-sm font-medium text-muted-foreground">{title}</h3>
            <Table label={`Held: ${title}`} project={project} tasks={held} why />
          </div>
        );
      })}
    </Group>
  );
}

function NotReady({ project, tasks }: { project: string; tasks: readonly Task[] }) {
  return (
    <details className="group flex flex-col gap-2">
      <summary className="flex cursor-pointer list-none items-center gap-2 font-heading text-lg font-semibold">
        <Icon name="tasks" className="text-ink-muted" />
        Planned
        <span className="font-mono text-sm font-bold text-muted-foreground">{tasks.length}</span>
        <span className="text-sm font-normal text-sage-ink group-open:hidden">Show</span>
      </summary>
      <div className="mt-2">
        <Table label="Planned" project={project} tasks={tasks} />
      </div>
    </details>
  );
}

const OPTIMISTIC_NOTE =
  "Optimistic: assumes each task it waits on finishes and merges first. The scheduler decides when it gets there.";

/** Why nothing in Next up starts now, when something project-wide holds it: its project paused, or no runner free. */
function whyNothingStarts(all: readonly Task[]): string | undefined {
  if (all.some((task) => task.hold === "paused")) {
    return "The project is paused: nothing starts until it resumes.";
  }
  const runners = all.find((task) => task.queue === "next" && task.hold === "runners");
  if (runners) {
    return `Nothing starts until a runner has a free slot${runners.hold_detail ? `: ${runners.hold_detail}` : "."}`;
  }
  return undefined;
}

function NextUp({
  project,
  next,
  joined,
  note,
}: {
  project: string;
  next: readonly Task[];
  joined: Joined;
  note: string | undefined;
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
      {note && <p className="text-sm text-muted-foreground">{note}</p>}
      {next.length + later.length > 0 ? (
        <Table
          label="Next up"
          project={project}
          tasks={[...next, ...later]}
          position
          joined={joined}
        />
      ) : (
        <p className="text-sm text-muted-foreground">Nothing is ready to start.</p>
      )}
    </Group>
  );
}

function Queue({ project, tasks }: { project: string; tasks: readonly Task[] }) {
  const joined: Joined = useMemo(
    () => new Map(optimisticQueue(tasks).map((entry) => [entry.task.key.toLowerCase(), entry])),
    [tasks],
  );
  const of = (queue: NonNullable<Task["queue"]>) => tasks.filter((task) => task.queue === queue);
  const [running, next, notReady] = [of("running"), of("next"), of("not_ready")];
  // a task that joins the queue shows there, not again among the held
  const held = of("held").filter((task) => !joined.has(task.key.toLowerCase()));
  return (
    <>
      {running.length > 0 && (
        <Group title="Running now" icon="runs" count={running.length}>
          <Table label="Running now" project={project} tasks={running} />
        </Group>
      )}
      <NextUp project={project} next={next} joined={joined} note={whyNothingStarts(tasks)} />
      {held.length > 0 && <Held project={project} tasks={held} />}
      {notReady.length > 0 && <NotReady project={project} tasks={notReady} />}
    </>
  );
}

/** The Queue view: every open task of the project, where it stands in the queue. */
export function TasksQueue({ project }: { project: string }) {
  const tasks = useQuery(tasksQuery(project));
  return (
    <div className="flex flex-col gap-6">
      {tasks.isPending && <Loading label="Loading tasks…" />}
      {tasks.isError && (
        <ErrorState message="Could not load the tasks." onRetry={() => void tasks.refetch()} />
      )}
      {tasks.data?.length === 0 && <Empty title="No open tasks" />}
      {tasks.data && tasks.data.length > 0 && <Queue project={project} tasks={tasks.data} />}
    </div>
  );
}
