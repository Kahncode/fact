import type { Schemas } from "@/api/client";
import { heldNeed } from "@/components/needs-you/need";
import { NeedsYou } from "@/components/needs-you/needs-you";
import { taskHold } from "@/lib/holds";

type Detail = Schemas["TaskDetail"];

// The task page's Needs you card: what the task or its runs need from a person (`TaskDetail.needs`), else its hold,
// answered right here as anywhere else.

export function TaskNeedsYou({ project, task }: { project: string; task: Detail }) {
  if (task.needs) return <NeedsYou need={task.needs} project={project} taskHere={task.key} />;
  const held = task.state === "needs_human" || taskHold(task) === "needs_human";
  return held ? <NeedsYou need={heldNeed(task.key)} project={project} /> : null;
}
