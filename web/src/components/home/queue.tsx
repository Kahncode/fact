import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { tasksQuery } from "@/api/task-queries";
import { HomeRow } from "@/components/home/home-row";
import { useRunning } from "@/components/home/home-data";
import { RunningRows } from "@/components/home/running";
import { HOME_SHOWN, HomeSection, More } from "@/components/home/section";
import { Icon } from "@/components/icons";
import { TaskLink } from "@/components/links";
import { ErrorState, Loading } from "@/components/states";
import { HOLD_LABELS, HOLD_ORDER } from "@/lib/holds";
import type { IconName } from "@/lib/icons";
import { cn } from "@/lib/utils";
import type { Status } from "@/lib/status";
import { StatusDot } from "@/components/ui/status-dot";
import { Heading } from "@/components/ui/heading";
import { Surface } from "@/components/ui/surface";

// A project Home's Queue (docs/spec/11-ui-and-notifications.md, Home), one card: what runs (one row per task, with
// what its run does), what is up next in the scheduler's order (a task waiting only on tasks running or up next is
// there too, "after" them), and how many tasks are held, by why. Its heading opens the Tasks page's Queue. No pool, cap
// or slot detail: a run asking for its slot back is running, and a task waiting for a slot is simply next.

type Task = Schemas["TaskOut"];
type Hold = Schemas["Hold"];

interface Next {
  task: Task;
  after: string[]; // the tasks it waits on, all running or up next
}

/** Up next in start order, then the tasks waiting only on those or on running ones; and the rest held, by reason. */
function queueOf(tasks: readonly Task[]): { next: Next[]; held: Map<Hold | "other", number> } {
  const next: Next[] = tasks
    .filter((task) => task.queue === "next")
    .sort((a, b) => (a.position ?? 0) - (b.position ?? 0))
    .map((task) => ({ task, after: [] }));
  const moving = new Set(
    tasks
      .filter((t) => t.queue === "next" || t.queue === "running")
      .map((t) => t.key.toLowerCase()),
  );
  const held = new Map<Hold | "other", number>();
  for (const task of tasks.filter((t) => t.queue === "held")) {
    const reason = task.task_hold ?? task.hold ?? "other";
    const after = task.blocked_by;
    if (
      reason === "dependency" &&
      after.length > 0 &&
      after.every((k) => moving.has(k.toLowerCase()))
    ) {
      next.push({ task, after });
      continue;
    }
    held.set(reason, (held.get(reason) ?? 0) + 1);
  }
  return { next, held };
}

function Part({
  icon,
  title,
  count,
  first = false,
  children,
}: {
  icon: IconName;
  title: string;
  count: number;
  first?: boolean;
  children: ReactNode;
}) {
  return (
    <div className={cn("flex flex-col", !first && "mt-1 border-t pt-1")}>
      <Heading level="label" className="flex items-center gap-1.5 px-3 pt-1.5 pb-0.5">
        <Icon name={icon} />
        {title} <span className="font-mono font-bold">{count}</span>
      </Heading>
      {children}
    </div>
  );
}

function NextRow({ entry, index, project }: { entry: Next; index: number; project: string }) {
  const { task, after } = entry;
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
      right={task.effective_priority ?? task.priority}
    />
  );
}

const HELD_STATUS: Partial<Record<Hold | "other", Status>> = {
  needs_human: "waiting",
  failure_cap: "failed",
};

function Held({ project, held }: { project: string; held: Map<Hold | "other", number> }) {
  const reasons = [...HOLD_ORDER, "other" as const].filter((reason) => held.has(reason));
  if (reasons.length === 0) return null;
  const total = [...held.values()].reduce((sum, count) => sum + count, 0);
  return (
    <p className="mt-auto flex flex-wrap items-center gap-1.5 border-t px-3 pt-2 pb-1.5 text-xs">
      <span className="text-muted-foreground">
        Held <span className="font-mono">{total}</span>:
      </span>
      {reasons.map((reason) => (
        <Link
          key={reason}
          to="/projects/$project/tasks"
          params={{ project }}
          className="inline-flex items-center gap-1.5 rounded-md bg-paper-sunken px-2 py-px hover:text-sage-ink"
        >
          <StatusDot status={HELD_STATUS[reason] ?? "queued"} size={8} />
          {held.get(reason)}{" "}
          {reason === "other" ? "not offered" : HOLD_LABELS[reason].toLowerCase()}
        </Link>
      ))}
    </p>
  );
}

/** The project's Queue: Running, Next up and Held, in one card. */
export function Queue({ project }: { project: string }) {
  const tasks = useQuery(tasksQuery(project));
  const { runs, rows: running } = useRunning(project);
  const link = { to: "/projects/$project/tasks", params: { project } } as const;
  const { next, held } = queueOf(tasks.data ?? []);
  const pending = tasks.isPending || runs.isPending;
  return (
    <HomeSection
      id="home-queue"
      title="Queue"
      count={pending ? undefined : running.length + next.length}
      link={link}
    >
      {pending && <Loading label="Loading the queue…" />}
      {(tasks.isError || runs.isError) && (
        <ErrorState
          message="Could not load the queue."
          onRetry={() => {
            void tasks.refetch();
            void runs.refetch();
          }}
        />
      )}
      {!pending && !tasks.isError && !runs.isError && (
        <Surface padding="none" className="flex grow flex-col py-1">
          <Part icon="runs" title="Running" count={running.length} first>
            {running.length === 0 ? (
              <p className="px-3 py-1.5 text-sm text-muted-foreground">Nothing is running.</p>
            ) : (
              <RunningRows rows={running} project={project} label="Running" />
            )}
            <More hidden={running.length - HOME_SHOWN} link={link} />
          </Part>
          <Part icon="queue" title="Next up" count={next.length}>
            {next.length === 0 ? (
              <p className="px-3 py-1.5 text-sm text-muted-foreground">No task is ready.</p>
            ) : (
              <ol aria-label="Next up" className="flex flex-col">
                {next.slice(0, HOME_SHOWN).map((entry, index) => (
                  <NextRow key={entry.task.key} entry={entry} index={index} project={project} />
                ))}
              </ol>
            )}
            <More hidden={next.length - HOME_SHOWN} link={link} />
          </Part>
          <Held project={project} held={held} />
        </Surface>
      )}
    </HomeSection>
  );
}
