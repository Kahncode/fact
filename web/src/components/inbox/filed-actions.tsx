import { useState } from "react";

import { canDrop, useTask } from "@/api/task-queries";
import { Icon } from "@/components/icons";
import { DropButton, DropForm } from "@/components/tasks/drop-task";
import { usePlan } from "@/components/tasks/use-plan";
import { Button } from "@/components/ui/button";
import { hasDraft, planLabel } from "@/lib/planning-draft";
import { taskStatus } from "@/lib/task-status";

// A filed task's inbox item (`task_filed`, docs/spec/11-ui-and-notifications.md, Notifications) has two actions while
// its task is an idea or a planned task: Plan, which starts planning it and opens its planning view (Resume planning
// while it holds a draft, as on its page), and Drop. A filed task is mostly an idea nobody asked for: the person turns
// it into work or clears it there without opening the task. Either resolves the item (a run of the task, or its
// closing). No other notification type offers them.

const TRIAGED_HERE = new Set(["idea", "planned"]);

/** Plan and Drop, Drop's form replacing them, while the item's task is an `Idea` or `Planned`; nothing otherwise. */
export function FiledActions({ project, taskKey }: { project: string; taskKey: string }) {
  const task = useTask(project, taskKey);
  const { plan, start } = usePlan(project);
  const [open, setOpen] = useState(false);
  const detail = task.data;
  if (!detail || task.isPlaceholderData) return null;
  if (!TRIAGED_HERE.has(taskStatus(detail).state)) return null;
  const close = () => {
    setOpen(false);
  };
  if (open) {
    return <DropForm project={project} taskKey={detail.key} onDone={close} onCancel={close} />;
  }
  return (
    <div className="flex flex-wrap items-center gap-2">
      <Button
        writes
        variant="secondary"
        size="sm"
        pending={plan.isPending}
        onClick={() => {
          start(detail.key, hasDraft(detail));
        }}
      >
        <Icon name="ai" />
        {planLabel(detail)}
      </Button>
      {canDrop(detail) && (
        <DropButton
          size="sm"
          onClick={() => {
            setOpen(true);
          }}
        />
      )}
      {plan.error && (
        <p role="alert" className="basis-full text-sm text-status-failed">
          {plan.error.message}
        </p>
      )}
    </div>
  );
}
