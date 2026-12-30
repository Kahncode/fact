import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useId } from "react";

import type { Schemas } from "@/api/client";
import { tasksByKeyQuery } from "@/api/task-list-queries";
import type { Task } from "@/api/task-queries";
import { TaskLink, TrackerIcon } from "@/components/links";
import { Heading } from "@/components/ui/heading";
import { CARD } from "@/components/ui/surface";
import { stepTasks, stepTaskCount } from "@/lib/step-tasks";
import { shortKey, trackerUrl } from "@/lib/task-key";
import { cn } from "@/lib/utils";

// The tasks a step created, edited and closed (`stepTasks`), the Tasks tab of its output (docs/spec/ui-runs.md, Step output). One row
// per task, its title from the task mirror linking to its page, its key and the tracker icon; a key the mirror no
// longer has shows the key alone. Nothing for a step that filed none.

type Step = Schemas["StepOut"];

function Row({
  project,
  taskKey,
  task,
}: {
  project: string | undefined;
  taskKey: string;
  task: Task | undefined;
}) {
  if (!task) {
    return (
      <li className="flex min-w-0 items-center px-2 py-1">
        <TaskLink project={project} taskKey={taskKey} />
      </li>
    );
  }
  const tracker = task.url ?? trackerUrl(taskKey);
  return (
    <li className="flex min-w-0 items-center gap-2 px-2 py-1 text-sm">
      {project ? (
        <Link
          to="/projects/$project/tasks/$key"
          params={{ project, key: taskKey }}
          className="min-w-0 flex-1 truncate text-sage-ink hover:underline"
        >
          {task.title}
        </Link>
      ) : (
        <span className="min-w-0 flex-1 truncate">{task.title}</span>
      )}
      <span className="shrink-0 font-mono text-xs text-muted-foreground" title={taskKey}>
        {shortKey(taskKey)}
      </span>
      {tracker && <TrackerIcon url={tracker} taskKey={taskKey} />}
    </li>
  );
}

function Group({
  title,
  project,
  taskKeys,
  mirror,
}: {
  title: string;
  project: string | undefined;
  taskKeys: string[];
  mirror: Map<string, Task>;
}) {
  const id = useId();
  if (taskKeys.length === 0) return null;
  return (
    <div role="group" aria-labelledby={id} className="flex flex-col gap-1">
      <Heading id={id} level="label" as="h4">
        {title}
      </Heading>
      <ul className={cn(CARD, "flex flex-col p-1")}>
        {taskKeys.map((key) => (
          <Row key={key} project={project} taskKey={key} task={mirror.get(key.toLowerCase())} />
        ))}
      </ul>
    </div>
  );
}

export function StepTasks({ step, project }: { step: Step; project: string | undefined }) {
  const { created, edited, closed } = stepTasks(step);
  const any = stepTaskCount(step) > 0;
  // from the mirror, closed ones too: a filed task may be done since
  const tasks = useQuery({
    ...tasksByKeyQuery(project ?? "", [...created, ...edited, ...closed]),
    enabled: any && project !== undefined,
  });
  if (!any) return null;
  const mirror = new Map((tasks.data ?? []).map((task) => [task.key.toLowerCase(), task]));
  return (
    <div className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto">
      <Group title="Created" project={project} taskKeys={created} mirror={mirror} />
      <Group title="Edited" project={project} taskKeys={edited} mirror={mirror} />
      <Group title="Closed" project={project} taskKeys={closed} mirror={mirror} />
    </div>
  );
}
