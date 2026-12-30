import { useQuery } from "@tanstack/react-query";

import { taskQuery } from "@/api/task-queries";
import { TaskLink } from "@/components/links";
import { CardActions, CardBadge } from "@/components/plan/card-parts";
import { CardBody, CardDetails, Shell, type CardProps } from "@/components/plan/proposal-cards";
import { ErrorState, Loading } from "@/components/states";
import type { TaskClose } from "@/lib/proposal";

// A card of the Tasks tab for a task the plan closes (docs/spec/planning-sessions.md, Closing tasks): dropped or done,
// its title, the reason fact comments on it, and its details, the task's text as its tracker has it now, with Ask the
// planner about this and Remove, which keeps it open. It has no planned/ready toggle and nothing to edit.

export function CloseCard({
  project,
  close,
  committed,
  editable,
  pending,
  onRemove,
  onAsk,
}: Omit<CardProps, "depth"> & {
  close: TaskClose;
  /** The commit closed it. */
  committed: boolean;
  onRemove: () => void;
}) {
  const task = useQuery(taskQuery(project, close.key));
  const title = task.data?.title ?? close.key;
  return (
    <Shell label={title} depth={0}>
      <div className="flex flex-wrap items-center gap-2">
        <CardBadge badge={close.action === "drop" && committed ? "dropped" : close.action} />
        <TaskLink project={project} taskKey={close.key} />
      </div>
      <p className="font-medium wrap-anywhere">{title}</p>
      <p className="reading text-sm wrap-anywhere whitespace-pre-wrap text-muted-foreground">
        {close.reason}
      </p>
      <CardDetails>
        {task.data ? (
          <CardBody body={task.data.body} criteria={task.data.acceptance_criteria} />
        ) : task.error ? (
          <ErrorState message="The task could not be read" error={task.error} />
        ) : (
          <Loading label="Reading the task…" />
        )}
        <CardActions
          disabled={!editable || pending}
          onAsk={() => {
            onAsk(`About closing ${close.key}: `);
          }}
          onRemove={onRemove}
        />
      </CardDetails>
    </Shell>
  );
}
