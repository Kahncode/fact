import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { tasksQuery } from "@/api/task-queries";
import { Markdown } from "@/components/markdown";
import { TaskActions } from "@/components/tasks/task-actions";
import {
  TaskKeyLink,
  TaskRunLink,
  TaskStateBadge,
  TrackerLink,
} from "@/components/tasks/task-bits";

type Detail = Schemas["TaskDetail"];

// A task's page (docs/spec/11-ui-and-notifications.md, Pages, refined: Task detail): what the tracker says of it,
// read-only, its relations, every run of it, and Run now and Mark ready. Editing happens in the tracker.

function same(a: string, b: string): boolean {
  return a.toLowerCase() === b.toLowerCase();
}

function Section({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section aria-label={title} className="flex flex-col gap-2">
      <h2 className="text-lg font-semibold">{title}</h2>
      {children}
    </section>
  );
}

function Term({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5">
      <dt className="text-xs text-muted-foreground">{term}</dt>
      <dd className="text-sm">{children}</dd>
    </div>
  );
}

function KeyList({
  project,
  keys,
  note,
}: {
  project: string;
  keys: string[];
  note?: (key: string) => string | undefined;
}) {
  if (keys.length === 0) return <span className="text-muted-foreground">none</span>;
  return (
    <ul className="flex flex-col gap-0.5">
      {keys.map((key) => (
        <li key={key} className="flex flex-wrap items-center gap-2">
          <TaskKeyLink project={project} taskKey={key} />
          {note?.(key) && <span className="text-xs text-muted-foreground">{note(key)}</span>}
        </li>
      ))}
    </ul>
  );
}

/** The open tasks of the project that depend on this one: what it blocks (read from the Tasks page's list). */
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
    <Section title="Relations">
      <dl className="grid gap-4 sm:grid-cols-2">
        <Term term="Depends on">
          <KeyList
            project={project}
            keys={task.depends_on}
            note={(key) => (waiting(key) ? "not done: blocks this task" : "done")}
          />
        </Term>
        <Term term="Blocks">
          {blocks ? (
            <KeyList project={project} keys={blocks} />
          ) : (
            <span className="text-muted-foreground">…</span>
          )}
        </Term>
        <Term term="Parent">
          {task.parent ? (
            <KeyList
              project={project}
              keys={[task.parent]}
              note={(key) =>
                gate && same(gate, key) ? "not marked ready: holds this task" : undefined
              }
            />
          ) : (
            <span className="text-muted-foreground">none</span>
          )}
        </Term>
        <Term term="Open sub-issues">
          <KeyList project={project} keys={task.sub_issues} />
        </Term>
      </dl>
    </Section>
  );
}

export function TaskDetail({ project, task }: { project: string; task: Detail }) {
  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-center gap-3">
        <code className="text-sm">{task.key}</code>
        {task.url && <TrackerLink url={task.url} />}
      </div>
      <dl className="flex flex-wrap gap-6">
        <Term term="State">
          <TaskStateBadge state={task.state} />
        </Term>
        <Term term="Type">{task.type}</Term>
        <Term term="Complexity">{task.complexity}</Term>
        <Term term="Priority">{task.priority}</Term>
        <Term term="Labels">
          {task.labels.length === 0 ? (
            <span className="text-muted-foreground">none</span>
          ) : (
            <ul aria-label="Labels" className="flex flex-wrap gap-1">
              {task.labels.map((label) => (
                <li
                  key={label}
                  className="rounded-md border bg-card px-1.5 py-0.5 font-mono text-xs"
                >
                  {label}
                </li>
              ))}
            </ul>
          )}
        </Term>
      </dl>
      <TaskActions project={project} task={task} detailed />
      <Section title="Description">
        {task.body.trim() ? (
          <Markdown text={task.body} className="rounded-md border bg-card p-4" />
        ) : (
          <p className="text-sm text-muted-foreground">No description.</p>
        )}
      </Section>
      {task.acceptance_criteria.length > 0 && (
        <Section title="Acceptance criteria">
          <ul className="flex flex-col gap-1">
            {task.acceptance_criteria.map((criterion) => (
              <li key={criterion} className="flex gap-2">
                <span aria-hidden="true">☐</span>
                <Markdown text={criterion} />
              </li>
            ))}
          </ul>
        </Section>
      )}
      <Relations project={project} task={task} />
      <Section title="Runs">
        {task.runs.length === 0 ? (
          <p className="text-sm text-muted-foreground">fact has not run this task yet.</p>
        ) : (
          <ul aria-label="Runs of the task" className="flex flex-col gap-1">
            {task.runs.map((run) => (
              <li key={run.id} className="flex flex-wrap items-center gap-3">
                <TaskRunLink project={project} run={run} />
                <code className="text-xs text-muted-foreground">{run.workflow_id}</code>
              </li>
            ))}
          </ul>
        )}
      </Section>
    </div>
  );
}
