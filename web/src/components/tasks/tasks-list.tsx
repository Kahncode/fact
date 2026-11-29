import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";

import { tasksQuery, type Task } from "@/api/task-queries";
import { DataTable } from "@/components/data-table";
import { Icon } from "@/components/icons";
import { Empty, ErrorState, Loading } from "@/components/states";
import { taskColumns } from "@/components/tasks/task-columns";
import { SearchNotice, TasksFilters } from "@/components/tasks/task-filters";
import { HOLD_LABELS, HOLD_ORDER } from "@/lib/holds";
import type { IconName } from "@/lib/icons";
import { matchesSearch, type TasksSearch } from "@/lib/tasks-search";

// The Tasks page's body (docs/spec/11-ui-and-notifications.md, Pages, refined: Tasks): the queue, what comes next.
// It lists fact's copy of the project's tasks (the task mirror), each placed in the queue by the API from the
// scheduler's own preview: running now, next up in start order, held (grouped by what holds them), and the tasks not
// marked ready, folded. The search and filters apply in the page; a whole row opens fact's page of the task.

function Group({
  title,
  icon,
  count,
  children,
}: {
  title: string;
  icon: IconName;
  count: number;
  children: ReactNode;
}) {
  return (
    <section aria-label={title} className="flex flex-col gap-2">
      <h2 className="flex items-center gap-2 text-lg font-semibold">
        <Icon name={icon} className="text-ink-muted" />
        {title}
        <span className="font-mono text-sm font-bold text-muted-foreground">{count}</span>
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
}: {
  label: string;
  project: string;
  tasks: readonly Task[];
  position?: boolean;
  why?: boolean;
}) {
  return (
    <DataTable
      label={label}
      columns={taskColumns(project, { position, why })}
      rows={tasks}
      rowKey={(task) => task.key}
      rowProps={(task) => ({ "data-task": task.key })}
      linked
      minWidth="min-w-[56rem]"
    />
  );
}

function Held({ project, tasks }: { project: string; tasks: readonly Task[] }) {
  const groups = [...HOLD_ORDER, null].flatMap((hold) => {
    const held = tasks.filter((task) => (task.hold ?? null) === hold);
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
        Planned, not ready
        <span className="font-mono text-sm font-bold text-muted-foreground">{tasks.length}</span>
        <span className="text-sm font-normal text-sage-ink group-open:hidden">Show</span>
      </summary>
      <div className="mt-2">
        <Table label="Planned, not ready" project={project} tasks={tasks} />
      </div>
    </details>
  );
}

function Queue({ project, tasks }: { project: string; tasks: readonly Task[] }) {
  const of = (queue: NonNullable<Task["queue"]>) => tasks.filter((task) => task.queue === queue);
  const [running, next, held, notReady] = [of("running"), of("next"), of("held"), of("not_ready")];
  return (
    <>
      {running.length > 0 && (
        <Group title="Running now" icon="runs" count={running.length}>
          <Table label="Running now" project={project} tasks={running} />
        </Group>
      )}
      <Group title="Next up" icon="queue" count={next.length}>
        {next.length > 0 ? (
          <Table label="Next up" project={project} tasks={next} position />
        ) : (
          <p className="text-sm text-muted-foreground">Nothing is ready to start.</p>
        )}
      </Group>
      {held.length > 0 && <Held project={project} tasks={held} />}
      {notReady.length > 0 && <NotReady project={project} tasks={notReady} />}
    </>
  );
}

/** The caller keeps `search` (the URL). */
export function TasksList({
  project,
  search,
  onSearchChange,
}: {
  project: string;
  search: TasksSearch;
  onSearchChange: (search: TasksSearch) => void;
}) {
  const tasks = useQuery(tasksQuery(project));
  const shown = (tasks.data ?? []).filter((task) => matchesSearch(task, search));
  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-col gap-2">
        <TasksFilters filters={search} onChange={onSearchChange} />
        <SearchNotice project={project} search={search} />
      </div>
      {tasks.isPending && <Loading label="Loading tasks…" />}
      {tasks.isError && (
        <ErrorState message="Could not load the tasks." onRetry={() => void tasks.refetch()} />
      )}
      {tasks.data && shown.length === 0 && <Empty title="No open tasks match" />}
      {shown.length > 0 && <Queue project={project} tasks={shown} />}
    </div>
  );
}
