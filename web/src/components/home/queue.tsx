import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { firstTasksQuery } from "@/api/task-list-queries";
import { HomeRow } from "@/components/home/home-row";
import { useRunning } from "@/components/home/home-data";
import { RunningRows } from "@/components/home/running";
import { HomeSection, More } from "@/components/home/section";
import { Icon } from "@/components/icons";
import { TaskLink } from "@/components/links";
import { Empty, ErrorState, Loading } from "@/components/states";
import type { IconName } from "@/lib/icons";
import { cn } from "@/lib/utils";
import { Heading } from "@/components/ui/heading";
import { Surface } from "@/components/ui/surface";

// A project Home's Queue (docs/spec/ui-home.md, Home), one card: what runs (one row per task, with what its run does),
// those whose run is paused, and what is up next in the scheduler's order (a task waiting only on tasks running or up
// next is there too, "after" them). They share a few rows, what runs first (`shareRows`). What is held is not here, so
// an empty queue shows as one. Its heading opens the Tasks page's Queue. No pool, cap or slot detail: a run asking for
// its slot back is running, and a task waiting for a slot is simply next.

type Task = Schemas["TaskOut"];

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

/** How many rows the whole card shows, shared by its parts. */
const QUEUE_SHOWN = 8;

/**
 * How many rows each part shows, given how many it has, in order of priority: one each, so no part's count goes
 * without a row, then the rest to the first part that still has some.
 */
function shareRows(totals: readonly number[]): number[] {
  const shares = totals.map((total) => Math.min(total, 1));
  let left = QUEUE_SHOWN - shares.reduce((sum, share) => sum + share, 0);
  return totals.map((total, index) => {
    const share = shares[index] ?? 0;
    const extra = Math.min(left, total - share);
    left -= extra;
    return share + extra;
  });
}

/** The project's Queue: Running, Paused and Next up, in one card, each only when it has something. */
export function Queue({ project }: { project: string }) {
  const next = useQuery(firstTasksQuery(project, { queue_group: "next" }, QUEUE_SHOWN));
  const { runs, running, paused } = useRunning(project);
  const link = { to: "/projects/$project/tasks", params: { project } } as const;
  const reads = [next, runs];
  const pending = reads.some((read) => read.isPending);
  const failed = reads.find((read) => read.isError);
  const upNext = next.data?.total ?? 0;
  const pausedRuns = {
    to: "/projects/$project/runs",
    params: { project },
    search: { status: "paused" },
  } as const;
  const total = running.length + paused.length + upNext;
  const [shownRunning = 0, shownPaused = 0, shownNext = 0] = shareRows([
    running.length,
    paused.length,
    upNext,
  ]);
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
          <Part icon="runs" title="Running" count={running.length}>
            <RunningRows rows={running.slice(0, shownRunning)} project={project} label="Running" />
            <More hidden={running.length - shownRunning} link={link} />
          </Part>
          <Part icon="held" title="Paused" count={paused.length}>
            <RunningRows rows={paused.slice(0, shownPaused)} project={project} label="Paused" />
            <More hidden={paused.length - shownPaused} link={pausedRuns} />
          </Part>
          <Part icon="queue" title="Next up" count={upNext}>
            <ol aria-label="Next up" className="flex flex-col">
              {next.data?.tasks.slice(0, shownNext).map((task, index) => (
                <NextRow key={task.key} task={task} index={index} project={project} />
              ))}
            </ol>
            <More hidden={upNext - shownNext} link={link} />
          </Part>
        </Surface>
      )}
    </HomeSection>
  );
}
