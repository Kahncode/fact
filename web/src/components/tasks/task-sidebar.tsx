import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { tasksQuery } from "@/api/task-queries";
import { TaskLink } from "@/components/links";
import { Priority, TaskStateBadge } from "@/components/tasks/task-bits";
import { HOLD_LABELS } from "@/lib/holds";

type Detail = Schemas["TaskDetail"];

// A task page's sidebar, like a GitHub issue's: only what fact controls or what is explicit (its state and place in
// the queue, fact's labels and fields, its relations); everything else is in the task tracker.

function same(a: string, b: string): boolean {
  return a.toLowerCase() === b.toLowerCase();
}

function Item({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-1 border-b pb-3 last:border-b-0">
      <dt className="text-xs font-medium text-muted-foreground">{term}</dt>
      <dd className="min-w-0 text-sm">{children}</dd>
    </div>
  );
}

function KeyList({
  project,
  keys,
  note,
}: {
  project: string;
  keys: readonly string[];
  note?: (key: string) => string | undefined;
}) {
  if (keys.length === 0) return <span className="text-muted-foreground">none</span>;
  return (
    <ul className="flex flex-col gap-0.5">
      {keys.map((key) => (
        <li key={key} className="flex flex-wrap items-center gap-x-2">
          <TaskLink project={project} taskKey={key} />
          {note?.(key) && <span className="text-xs text-muted-foreground">{note(key)}</span>}
        </li>
      ))}
    </ul>
  );
}

/** Where the task stands in the queue, as the scheduler's preview puts it. */
function QueuePlace({ task }: { task: Detail }) {
  if (task.queue === "running") return <span>Running</span>;
  if (task.queue === "next") {
    return (
      <span>
        <span className="font-mono font-bold">#{task.position}</span> in the queue
        {task.hold && <span className="text-muted-foreground"> · {HOLD_LABELS[task.hold]}</span>}
      </span>
    );
  }
  if (task.queue === "held") {
    return (
      <span title={task.hold_detail || undefined}>
        Held{task.hold && `: ${HOLD_LABELS[task.hold]}`}
      </span>
    );
  }
  if (task.queue === "not_ready") return <span>Not marked ready</span>;
  return <span className="text-muted-foreground">Not in fact&apos;s queue</span>;
}

/** The open tasks of the project that depend on this one: what it blocks (from fact's copy of the tasks). */
function useBlocks(project: string, key: string): string[] | undefined {
  const tasks = useQuery(tasksQuery(project));
  return tasks.data
    ?.filter((other) => other.depends_on.some((dep) => same(dep, key)))
    .map((other) => other.key);
}

function Relations({ project, task }: { project: string; task: Detail }) {
  const blocks = useBlocks(project, task.key);
  const waiting = (key: string) => task.blocked_by.some((b) => same(b, key));
  // An ancestor not marked ready holds the task as a dependency not done does; it comes first in `blocked_by`.
  const gate = task.blocked_by.find((b) => !task.depends_on.some((dep) => same(dep, b)));
  return (
    <>
      <Item term="Parent">
        <KeyList
          project={project}
          keys={task.parent ? [task.parent] : []}
          note={(key) =>
            gate && same(gate, key) ? "not marked ready: holds this task" : undefined
          }
        />
      </Item>
      <Item term="Open sub-issues">
        <KeyList project={project} keys={task.sub_issues} />
      </Item>
      <Item term="Depends on">
        <KeyList
          project={project}
          keys={task.depends_on}
          note={(key) => (waiting(key) ? "not done" : "done")}
        />
      </Item>
      <Item term="Blocks">
        {blocks ? <KeyList project={project} keys={blocks} /> : <span>…</span>}
      </Item>
    </>
  );
}

export function TaskSidebar({ project, task }: { project: string; task: Detail }) {
  return (
    <dl aria-label="About the task" className="flex flex-col gap-3">
      <Item term="State">
        <div className="flex flex-col gap-1">
          <TaskStateBadge state={task.state} />
          <QueuePlace task={task} />
        </div>
      </Item>
      <Item term="Labels">
        {task.labels.length === 0 ? (
          <span className="text-muted-foreground">none</span>
        ) : (
          <ul aria-label="Labels" className="flex flex-wrap gap-1">
            {task.labels.map((label) => (
              <li key={label} className="rounded-md border bg-card px-1.5 py-0.5 font-mono text-xs">
                {label}
              </li>
            ))}
          </ul>
        )}
      </Item>
      <Item term="Type">{task.type}</Item>
      <Item term="Complexity">{task.complexity}</Item>
      <Item term="Priority">
        <Priority task={task} />
      </Item>
      <Relations project={project} task={task} />
    </dl>
  );
}
