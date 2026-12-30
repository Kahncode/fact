import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { firstTasksQuery, queueQuery } from "@/api/task-list-queries";
import { HomeRow } from "@/components/home/home-row";
import { useRunning } from "@/components/home/home-data";
import { RunningRows } from "@/components/home/running";
import { HOME_SHOWN, HomeSection, More } from "@/components/home/section";
import { Icon } from "@/components/icons";
import { TaskLink } from "@/components/links";
import { Empty, ErrorState, Loading } from "@/components/states";
import type { IconName } from "@/lib/icons";
import { HELD_TITLES, isHeldGroup } from "@/lib/queue-groups";
import { cn } from "@/lib/utils";
import type { Status } from "@/lib/status";
import { StatusDot } from "@/components/ui/status-dot";
import { Heading } from "@/components/ui/heading";
import { Surface } from "@/components/ui/surface";

// A project Home's Queue (docs/spec/ui-home.md, Home), one card: what runs (one row per task, with
// what its run does), those whose run is paused, what is up next in the scheduler's order (a task waiting only on tasks running or up next is
// there too, "after" them), and how many tasks are held, by why. Its heading opens the Tasks page's Queue. No pool, cap
// or slot detail: a run asking for its slot back is running, and a task waiting for a slot is simply next.

type Task = Schemas["TaskOut"];
type QueueGroup = Schemas["QueueGroup"];

/** A part of the card; nothing when it is empty. */
function Part({
  icon,
  title,
  count,
  children,
}: {
  icon: IconName;
  title: string;
  count: number;
  children: ReactNode;
}) {
  if (count === 0) return null;
  return (
    <div className="flex flex-col not-first:mt-1 not-first:border-t not-first:pt-1">
      <Heading level="label" className="flex items-center gap-1.5 px-3 pt-1.5 pb-0.5">
        <Icon name={icon} />
        {title} <span className="font-mono font-bold">{count}</span>
      </Heading>
      {children}
    </div>
  );
}

function NextRow({ task, index, project }: { task: Task; index: number; project: string }) {
  const after = task.after ?? [];
  return (
    <HomeRow
      marker={
        <span
          className={cn(
            "font-mono text-sm",
            after.length > 0 ? "text-muted-foreground" : "font-bold",
          )}
        >
          {index + 1}
        </span>
      }
      title={task.title || task.key}
      sub={
        <>
          <TaskLink project={project} taskKey={task.key} url={task.url} short row inline />
          {after.length > 0 && (
            <span>
              after{" "}
              {after.map((key, at) => (
                <span key={key}>
                  {at > 0 && ", "}
                  <TaskLink project={project} taskKey={key} short inline />
                </span>
              ))}
            </span>
          )}
        </>
      }
      right={task.priority}
    />
  );
}

const HELD_STATUS: Partial<Record<QueueGroup, Status>> = { needs_you: "waiting" };

function Held({ project, groups }: { project: string; groups: Schemas["QueueGroupCount"][] }) {
  const total = groups.reduce((sum, { count }) => sum + count, 0);
  if (total === 0) return null;
  return (
    <p className="mt-auto flex flex-wrap items-center gap-1.5 px-3 pt-2 pb-1.5 text-xs not-first:border-t">
      <span className="text-muted-foreground">
        Held <span className="font-mono">{total}</span>:
      </span>
      {groups.map(({ group, count }) => (
        <Link
          key={group}
          to="/projects/$project/tasks"
          params={{ project }}
          className="inline-flex items-center gap-1.5 rounded-md bg-paper-sunken px-2 py-px hover:text-sage-ink"
        >
          <StatusDot status={HELD_STATUS[group] ?? "queued"} size={8} />
          {count} {isHeldGroup(group) && HELD_TITLES[group].toLowerCase()}
        </Link>
      ))}
    </p>
  );
}

/** The project's Queue: Running, Paused, Next up and Held, in one card, each only when it has something. */
export function Queue({ project }: { project: string }) {
  const queue = useQuery(queueQuery(project));
  const next = useQuery(firstTasksQuery(project, { queue_group: "next" }, HOME_SHOWN));
  const { runs, running, paused } = useRunning(project);
  const link = { to: "/projects/$project/tasks", params: { project } } as const;
  const reads = [queue, next, runs];
  const pending = reads.some((read) => read.isPending);
  const failed = reads.find((read) => read.isError);
  const upNext = next.data?.total ?? 0;
  const pausedRuns = {
    to: "/projects/$project/runs",
    params: { project },
    search: { status: "paused" },
  } as const;
  const held = (queue.data?.groups ?? []).filter(({ group }) => isHeldGroup(group));
  const empty =
    running.length + paused.length + upNext === 0 && held.every(({ count }) => count === 0);
  return (
    <HomeSection
      id="home-queue"
      title="Queue"
      count={pending ? undefined : running.length + paused.length + upNext}
      link={link}
    >
      {pending && <Loading label="Loading the queue…" />}
      {failed && (
        <ErrorState
          message="Could not load the queue"
          error={failed.error}
          onRetry={() => {
            for (const read of reads) void read.refetch();
          }}
        />
      )}
      {!pending && !failed && empty && (
        <Empty title="The queue is empty" sketch="ticked" size="small" />
      )}
      {!pending && !failed && !empty && (
        <Surface padding="none" className="flex grow flex-col py-1">
          <Part icon="runs" title="Running" count={running.length}>
            <RunningRows rows={running} project={project} label="Running" />
            <More hidden={running.length - HOME_SHOWN} link={link} />
          </Part>
          <Part icon="held" title="Paused" count={paused.length}>
            <RunningRows rows={paused} project={project} label="Paused" />
            <More hidden={paused.length - HOME_SHOWN} link={pausedRuns} />
          </Part>
          <Part icon="queue" title="Next up" count={upNext}>
            <ol aria-label="Next up" className="flex flex-col">
              {next.data?.tasks.map((task, index) => (
                <NextRow key={task.key} task={task} index={index} project={project} />
              ))}
            </ol>
            <More hidden={upNext - HOME_SHOWN} link={link} />
          </Part>
          <Held project={project} groups={held} />
        </Surface>
      )}
    </HomeSection>
  );
}
