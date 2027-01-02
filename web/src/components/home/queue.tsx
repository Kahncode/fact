import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { firstTasksQuery } from "@/api/task-list-queries";
import { HomeRow } from "@/components/home/home-row";
import { useInFlight } from "@/components/home/home-data";
import { RunningRows } from "@/components/home/running";
import { HOME_SHOWN, HomeSection, More } from "@/components/home/section";
import { Icon } from "@/components/icons";
import { TaskLink } from "@/components/links";
import { Empty, ErrorState, Loading } from "@/components/states";
import type { IconName } from "@/lib/icons";
import { cn } from "@/lib/utils";
import { Heading } from "@/components/ui/heading";
import { Surface } from "@/components/ui/surface";

// A project Home's Queue (docs/spec/ui-home.md, Home), one card: what runs (one row per task, with what its run does),
// those whose run is paused, and what is up next in the scheduler's order (a task waiting only on tasks running or up
// next is there too, "after" them). They share a few rows, what runs first. What is held is not here, so
// an empty queue shows as one. Its heading opens the Tasks page's Queue. No pool, cap or slot detail: a run asking for
// its slot back is running, and a task waiting for a slot is simply next.

type Task = Schemas["TaskOut"];

/** A part of the card, `count` being all it has; nothing when none of its rows show. */
function Part({
  icon,
  title,
  count,
  shown,
  children,
}: {
  icon: IconName;
  title: string;
  count: number;
  shown: number;
  children: ReactNode;
}) {
  if (shown === 0) return null;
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

/**
 * The project's Queue: Running, then Paused, then Next up, in one card. They share its few rows (`HOME_SHOWN`) in that
 * order, so what is next shows only where what runs leaves room, and one line says how many more there are.
 */
export function Queue({ project }: { project: string }) {
  const next = useQuery(firstTasksQuery(project, { queue_group: "next" }, HOME_SHOWN));
  const { reads: going, running, paused } = useInFlight(project);
  const link = { to: "/projects/$project/tasks", params: { project } } as const;
  const reads = [next, ...going];
  const pending = reads.some((read) => read.isPending);
  const failed = reads.find((read) => read.isError);
  const upNext = next.data?.total ?? 0;
  const total = running.total + paused.total + upNext;
  const shownRunning = running.rows.slice(0, HOME_SHOWN);
  const shownPaused = paused.rows.slice(0, HOME_SHOWN - shownRunning.length);
  const room = HOME_SHOWN - shownRunning.length - shownPaused.length;
  const shownNext = (next.data?.tasks ?? []).slice(0, room);
  const shown = shownRunning.length + shownPaused.length + shownNext.length;
  return (
    <HomeSection id="home-queue" title="Queue" count={pending ? undefined : total} link={link}>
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
      {!pending && !failed && total === 0 && (
        <Empty title="The queue is empty" sketch="ticked" size="small" />
      )}
      {!pending && !failed && total > 0 && (
        <Surface padding="none" className="flex grow flex-col py-1">
          <Part icon="runs" title="Running" count={running.total} shown={shownRunning.length}>
            <RunningRows rows={shownRunning} project={project} label="Running" />
          </Part>
          <Part icon="held" title="Paused" count={paused.total} shown={shownPaused.length}>
            <RunningRows rows={shownPaused} project={project} label="Paused" />
          </Part>
          <Part icon="queue" title="Next up" count={upNext} shown={shownNext.length}>
            <ol aria-label="Next up" className="flex flex-col">
              {shownNext.map((task, index) => (
                <NextRow key={task.key} task={task} index={index} project={project} />
              ))}
            </ol>
          </Part>
          <div className="mt-auto flex flex-col">
            <More hidden={total - shown} link={link} />
          </div>
        </Surface>
      )}
    </HomeSection>
  );
}
