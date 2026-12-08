import { useState } from "react";

import { canDrop, useTask } from "@/api/task-queries";
import { DropButton, DropForm } from "@/components/tasks/drop-task";
import { taskStatus } from "@/lib/task-status";

// A filed task's inbox item (`task_filed`, docs/spec/11-ui-and-notifications.md, Notifications) has one action, Drop,
// while its task is an idea: a filed task is mostly an idea nobody asked for, and dropping it there clears it without
// opening the task. Dropping it closes the task, which resolves the item. No other notification type offers Drop.

/** Drop, with its form under it, while the item's task is an `Idea`; nothing otherwise. */
export function FiledDrop({ project, taskKey }: { project: string; taskKey: string }) {
  const task = useTask(project, taskKey);
  const [open, setOpen] = useState(false);
  const detail = task.data;
  if (!detail || task.isPlaceholderData) return null;
  if (taskStatus(detail).state !== "idea" || !canDrop(detail)) return null;
  const close = () => {
    setOpen(false);
  };
  return open ? (
    <DropForm project={project} taskKey={detail.key} onDone={close} onCancel={close} />
  ) : (
    <div>
      <DropButton
        size="sm"
        onClick={() => {
          setOpen(true);
        }}
      />
    </div>
  );
}
