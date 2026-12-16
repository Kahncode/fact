import { useState } from "react";

import { StepLink, type TurnStep } from "@/components/plan/step-link";
import { CopyBox } from "@/components/ui/copy-button";
import { StatusDot } from "@/components/ui/status-dot";
import { CARD } from "@/components/ui/surface";
import { Tag } from "@/components/ui/chip";
import { taskSeconds, type BackgroundStatus, type BackgroundTask } from "@/lib/background-work";
import { formatDuration } from "@/lib/format";
import type { Status } from "@/lib/status";
import { turnWork } from "@/lib/turn-transcript";
import { useNow } from "@/lib/use-now";
import { callLabel, workSummary } from "@/lib/work-summary";
import { cn } from "@/lib/utils";

// The work a chat's turn started in the background (docs/spec/11-ui-and-notifications.md, Planning view): one row per
// agent, command or monitor with its own status and time, as its tool call returned at once and says neither. A row
// opens in place: an agent's work so far and its last words, a command as it was run.

const DOTS: Record<BackgroundStatus, Status> = {
  running: "running",
  done: "passed",
  failed: "failed",
  stopped: "queued",
  unfinished: "queued",
};

const WORDS: Record<BackgroundStatus, string> = {
  running: "running",
  done: "done",
  failed: "failed",
  stopped: "stopped",
  unfinished: "still running when the turn ended",
};

/** Its time, counting up while it runs. */
function Elapsed({ task }: { task: BackgroundTask }) {
  const now = useNow();
  const seconds = taskSeconds(task, now);
  return seconds === undefined ? null : <>{formatDuration(seconds)}</>;
}

function AgentDetail({ task, cwd }: { task: BackgroundTask; cwd: string | undefined }) {
  if (!task.agent) return null;
  const { calls, reply } = turnWork(task.agent);
  const current = task.status === "running" ? calls.findLast((call) => !call.result) : undefined;
  return (
    <>
      {calls.length > 0 && <p className="font-mono text-xs">{workSummary(calls)}</p>}
      {current && <p className="truncate font-mono text-xs">{callLabel(current, cwd)}</p>}
      {reply && <p className="text-sm wrap-anywhere whitespace-pre-wrap text-ink">{reply}</p>}
    </>
  );
}

function CommandDetail({ task }: { task: BackgroundTask }) {
  const command = task.call?.input.command;
  if (typeof command !== "string") return null;
  return (
    <CopyBox text={command} label="Copy the command">
      <pre className="font-mono text-xs wrap-anywhere whitespace-pre-wrap">{command}</pre>
    </CopyBox>
  );
}

function TaskRow({
  project,
  step,
  task,
  cwd,
}: {
  project: string;
  step: TurnStep;
  task: BackgroundTask;
  cwd: string | undefined;
}) {
  const [open, setOpen] = useState(false);
  const failed = task.status === "failed";
  return (
    <li className={cn("border-t first:border-t-0", failed && "bg-status-failed/10")}>
      <button
        type="button"
        aria-expanded={open}
        onClick={() => {
          setOpen(!open);
        }}
        className="flex w-full items-center gap-2 px-2.5 py-1.5 text-left text-sm transition-colors hover:bg-accent focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none focus-visible:ring-inset"
      >
        <StatusDot status={DOTS[task.status]} size={8} pulse={task.status === "running"} />
        <Tag muted>{task.taskType}</Tag>
        <span className={cn("min-w-0 flex-1 truncate", failed && "text-status-failed")}>
          {task.title || task.id}
        </span>
        <span
          className={cn(
            "shrink-0 font-mono text-xs text-muted-foreground",
            failed && "text-status-failed",
          )}
        >
          {task.status !== "running" && `${WORDS[task.status]} `}
          <Elapsed task={task} />
        </span>
      </button>
      {open && (
        <div className="flex flex-col gap-1.5 border-t bg-paper-sunken px-3 py-2 text-muted-foreground">
          {task.agent ? <AgentDetail task={task} cwd={cwd} /> : <CommandDetail task={task} />}
          <StepLink project={project} step={step} />
        </div>
      )}
    </li>
  );
}

export function BackgroundList({
  project,
  step,
  tasks,
  cwd,
}: {
  project: string;
  step: TurnStep;
  tasks: readonly BackgroundTask[];
  cwd: string | undefined;
}) {
  if (tasks.length === 0) return null;
  return (
    <ul aria-label="In the background" className={cn(CARD, "overflow-hidden")}>
      {tasks.map((task) => (
        <TaskRow key={task.id} project={project} step={step} task={task} cwd={cwd} />
      ))}
    </ul>
  );
}
