import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { useMarkReady } from "@/api/task-queries";
import { ChatLink } from "@/components/chats/chat-link";
import { Icon } from "@/components/icons";
import { OutsideSheet } from "@/components/header-actions";
import { TaskChatButton } from "@/components/tasks/task-chat-button";
import type { useRunNow } from "@/components/tasks/use-run-now";
import { ActionError } from "@/components/ui/action-error";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipTarget } from "@/components/ui/tooltip";
import { useReadOnly } from "@/lib/access";
import { planLabel } from "@/lib/planning-draft";

type TaskDetail = Schemas["TaskDetail"];
type RunNow = ReturnType<typeof useRunNow>;

// A task page's actions (docs/spec/ui-tasks.md, Task detail: Tasks): the Tasks page's rows have
// none, so a run starts only where the task is in view: its page, and a failed run's page (`RunNowButton`).

/** The Run now button, off with why in its tooltip while the task cannot start; it opens Run now's form. */
export function RunNowButton({
  runNow,
  variant = "default",
}: {
  runNow: RunNow;
  variant?: "default" | "secondary";
}) {
  const { hint, start } = runNow;
  const button = (
    <Button
      writes
      variant={variant}
      disabled={hint !== undefined}
      pending={start.isPending}
      onClick={runNow.runNow}
    >
      <Icon name="start" />
      Run now
    </Button>
  );
  // a public view's button says so itself; else why it cannot start, if it cannot
  if (useReadOnly()) return button;
  return (
    <Tooltip content={hint}>
      {/* a disabled button takes no pointer events: its focusable wrapper opens the tooltip */}
      <TooltipTarget>{button}</TooltipTarget>
    </Tooltip>
  );
}

/**
 * Plan (Chat once the task is past `Planned`, Open chat once its chat started, `planLabel`): start the task's chat, or
 * open the one started.
 */
export function PlanButton({
  project,
  task,
  primary,
}: {
  project: string;
  task: TaskDetail;
  primary: boolean;
}) {
  return (
    <TaskChatButton
      project={project}
      taskKey={task.key}
      label={planLabel(task)}
      variant={primary ? "default" : "secondary"}
    />
  );
}

/** Where the run going is followed: its page. */
export function OpenRun({
  project,
  run,
  variant = "default",
}: {
  project: string;
  run: { id: string };
  variant?: "default" | "secondary";
}) {
  return (
    <Button variant={variant} asChild>
      <Link to="/projects/$project/runs/$runId" params={{ project, runId: run.id }}>
        <Icon name="runs" />
        Open the run
      </Link>
    </Button>
  );
}

/** The chat going on the task, beside its page. */
export function OpenChat({ project, taskKey }: { project: string; taskKey: string }) {
  return (
    <Button asChild>
      <ChatLink project={project} chatKey={taskKey}>
        <Icon name="ai" />
        Open chat
      </ChatLink>
    </Button>
  );
}

/** Mark ready: the task joins the scheduler's queue; its error under the buttons. */
export function MarkReadyButton({ project, taskKey }: { project: string; taskKey: string }) {
  const ready = useMarkReady(project);
  return (
    <>
      <Button
        writes
        variant="secondary"
        pending={ready.isPending}
        onClick={() => {
          ready.mutate(taskKey);
        }}
      >
        <Icon name="ready" />
        Mark ready
      </Button>
      <OutsideSheet>
        <ActionError error={ready.error} className="basis-full lg:text-right" />
      </OutsideSheet>
    </>
  );
}
