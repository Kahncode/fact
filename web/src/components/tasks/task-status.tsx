import { Link } from "@tanstack/react-router";

import type { Task } from "@/api/task-queries";
import { PullRequestLink, TaskLink } from "@/components/links";
import { Tooltip } from "@/components/ui/tooltip";
import {
  blockedByTask,
  taskStatus,
  waitKeyLabel,
  type StatusDetail,
  type TaskStatus,
} from "@/lib/task-status";
import { cn } from "@/lib/utils";
import type { Status } from "@/lib/status";
import { StatusDot } from "@/components/ui/status-dot";
import { StatusChip } from "@/components/ui/chip";

// The Status cell of the Tasks page's tables (`@/lib/task-status` writes it): the task's state as a small status chip,
// linking to the run while one goes, over a detail line of a few words, links or a number. The tasks it waits on are
// short task links, each with a dot for that task's own status.

/** The project's tasks by lower-cased key: what a waited-on task's dot reads its status from. */
export type TaskIndex = ReadonlyMap<string, Task>;

function Dot({ tone, small = false }: { tone: Status; small?: boolean }) {
  return <StatusDot status={tone} size={small ? 8 : 10} />;
}

function WaitedOn({
  project,
  taskKey,
  own,
  index,
}: {
  project: string;
  taskKey: string;
  own: string;
  index: TaskIndex | undefined;
}) {
  const known = index?.get(taskKey.toLowerCase());
  const status = known ? taskStatus(known) : undefined;
  const words = status?.label ?? "Not in this project's open tasks";
  return (
    <span data-waits-on={taskKey} className="inline-flex items-center gap-1">
      <Tooltip content={words}>
        <span tabIndex={0} aria-label={words} className="inline-flex">
          <Dot tone={status?.tone ?? "queued"} small />
        </span>
      </Tooltip>
      <TaskLink project={project} taskKey={taskKey} label={waitKeyLabel(taskKey, own)} />
    </span>
  );
}

function Detail({
  detail,
  project,
  own,
  index,
}: {
  detail: StatusDetail;
  project: string;
  own: string;
  index: TaskIndex | undefined;
}) {
  switch (detail.lineType) {
    case "text":
      return <span>{detail.text}</span>;
    case "pr":
      return <PullRequestLink pr={detail.pr} />;
    case "position":
      return <span className="font-mono">#{detail.position} in queue</span>;
    case "after":
    case "blocks":
    case "keys":
      return (
        <span className="flex flex-wrap items-center gap-x-2">
          {detail.lineType === "after" && "after"}
          {detail.lineType === "blocks" && "blocks"}
          {detail.keys.map((key) => (
            <WaitedOn key={key} project={project} taskKey={key} own={own} index={index} />
          ))}
        </span>
      );
  }
}

function Words({ status, project }: { status: TaskStatus; project: string }) {
  const chip = (
    <StatusChip status={status.tone} size="sm" className={cn(status.runId && "hover:bg-accent")}>
      {status.label}
    </StatusChip>
  );
  if (!status.runId) return <span className="inline-flex">{chip}</span>;
  return (
    <Link
      to="/projects/$project/runs/$runId"
      params={{ project, runId: status.runId }}
      className="inline-flex w-fit"
    >
      {chip}
    </Link>
  );
}

/** A task's status: its words, and the detail line when there is one. */
export function TaskStatusCell({
  project,
  task,
  after,
  index,
}: {
  project: string;
  task: Task;
  after?: readonly string[] | undefined;
  index?: TaskIndex | undefined;
}) {
  const blocks = index && !after ? blockedByTask(task, index.values()) : [];
  const status = taskStatus(task, after, blocks);
  return (
    <div className="flex flex-col items-start gap-1 text-sm">
      <Words status={status} project={project} />
      {status.detail && (
        <span className="text-xs text-muted-foreground">
          <Detail detail={status.detail} project={project} own={task.key} index={index} />
        </span>
      )}
    </div>
  );
}
