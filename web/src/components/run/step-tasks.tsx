import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useId } from "react";

import type { Schemas } from "@/api/client";
import { tasksByKeyQuery } from "@/api/task-list-queries";
import type { Task } from "@/api/task-queries";
import { TaskLink, TrackerIcon } from "@/components/links";
import { Heading, HeadingCount } from "@/components/ui/heading";
import { CARD } from "@/components/ui/surface";
import { shortKey, trackerUrl } from "@/lib/task-key";
import { cn } from "@/lib/utils";

// The tasks a step filed, in its side panel (docs/spec/ui-runs.md, Run graph): an Apply (a planning
// run's, a report's) or the follow-ups step records the keys it created and edited in the step's `outputs.tasks`.
// One row per task, its title from the task mirror linking to its page, its key and the tracker icon; a key the
// mirror no longer has shows the key alone. Nothing for a step that filed none.

type Step = Schemas["StepOut"];

interface StepTaskKeys {
  created: string[];
  edited: string[];
}

function keys(value: unknown): string[] {
  return Array.isArray(value) ? value.filter((key): key is string => typeof key === "string") : [];
}

/** The keys a step created and edited, from its `outputs.tasks`; none when it recorded none. */
function stepTasks(step: Step): StepTaskKeys {
  const tasks = step.outputs?.tasks as { created?: unknown; edited?: unknown } | undefined;
  if (!tasks || typeof tasks !== "object") return { created: [], edited: [] };
  return { created: keys(tasks.created), edited: keys(tasks.edited) };
}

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
  const { created, edited } = stepTasks(step);
  const any = created.length + edited.length > 0;
  // from the mirror, closed ones too: a filed task may be done since
  const tasks = useQuery({
    ...tasksByKeyQuery(project ?? "", [...created, ...edited]),
    enabled: any && project !== undefined,
  });
  const id = useId();
  if (!any) return null;
  const mirror = new Map((tasks.data ?? []).map((task) => [task.key.toLowerCase(), task]));
  return (
    <section aria-labelledby={id} className="flex max-h-72 shrink-0 flex-col gap-2 overflow-y-auto">
      <Heading id={id} level="subsection">
        Tasks
        <HeadingCount value={created.length + edited.length} />
      </Heading>
      <Group title="Created" project={project} taskKeys={created} mirror={mirror} />
      <Group title="Edited" project={project} taskKeys={edited} mirror={mirror} />
    </section>
  );
}
