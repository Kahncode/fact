import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { tasksQuery, type Task } from "@/api/task-queries";
import { TaskLink } from "@/components/links";
import { Priority, TaskStateBadge } from "@/components/tasks/task-bits";
import { ScheduleFacts } from "@/components/tasks/task-schedule";
import { TotalCost } from "@/components/tasks/task-totals";
import { formatDuration } from "@/lib/format";
import { HOLD_LABELS, taskHold, taskHoldDetail } from "@/lib/holds";
import { optimisticQueue } from "@/lib/optimistic-queue";
import { isInternalKey } from "@/lib/task-key";
import { Tooltip } from "@/components/ui/tooltip";

type Detail = Schemas["TaskDetail"];

// A task page's sidebar, like a GitHub pull request's: sections separated by thin rules, each under a small muted
// heading, with only what fact controls or what is explicit (its state and place in the queue, fact's labels and
// fields, its runs added up, its relations); everything else is in the task tracker.

function same(a: string, b: string): boolean {
  return a.toLowerCase() === b.toLowerCase();
}

function Section({ term, children }: { term: string; children: ReactNode }) {
  return (
    <div className="flex flex-col gap-1.5 border-b py-3 first:pt-0 last:border-b-0">
      <dt className="font-sans text-xs font-semibold text-muted-foreground">{term}</dt>
      <dd className="min-w-0 text-sm">{children}</dd>
    </div>
  );
}

function None() {
  return <span className="text-muted-foreground">None</span>;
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
  if (keys.length === 0) return <None />;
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

/** Where the task would join the queue as it runs, if it would (`@/lib/optimistic-queue`). */
function Joins({
  project,
  place,
}: {
  project: string;
  place: { position: number; after: string[] };
}) {
  return (
    <span className="flex flex-wrap items-center gap-x-1 text-muted-foreground">
      Would be <span className="font-mono">#{place.position}</span> after
      {place.after.map((key) => (
        <TaskLink key={key} project={project} taskKey={key} short />
      ))}
    </span>
  );
}

/** Where the task stands in the queue, as the scheduler's preview puts it, with its most specific hold. */
function QueuePlace({
  project,
  task,
  list,
}: {
  project: string;
  task: Detail;
  list: readonly Task[] | undefined;
}) {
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
    const hold = taskHold(task);
    const joins = list && optimisticQueue(list).find((entry) => same(entry.task.key, task.key));
    return (
      <>
        <Tooltip content={taskHoldDetail(task)} side="left">
          <span tabIndex={0}>
            Held{hold && `: ${HOLD_LABELS[hold]}`}
            {hold !== task.hold && task.hold && (
              <span className="text-muted-foreground"> · {HOLD_LABELS[task.hold]}</span>
            )}
          </span>
        </Tooltip>
        {joins && <Joins project={project} place={joins} />}
      </>
    );
  }
  if (task.queue === "not_ready") return <span>Not marked ready</span>;
  return <span className="text-muted-foreground">Not in fact&apos;s queue</span>;
}

function Relations({
  project,
  task,
  list,
}: {
  project: string;
  task: Detail;
  list: readonly Task[] | undefined;
}) {
  const blocks = list
    ?.filter((other) => other.depends_on.some((dep) => same(dep, task.key)))
    .map((other) => other.key);
  const waiting = (key: string) => task.blocked_by.some((b) => same(b, key));
  // An ancestor not marked ready holds the task as a dependency not done does; it comes first in `blocked_by`.
  const gate = task.blocked_by.find((b) => !task.depends_on.some((dep) => same(dep, b)));
  return (
    <>
      <Section term="Parent">
        <KeyList
          project={project}
          keys={task.parent ? [task.parent] : []}
          note={(key) =>
            gate && same(gate, key) ? "not marked ready: holds this task" : undefined
          }
        />
      </Section>
      <Section term="Sub-issues">
        <KeyList project={project} keys={task.sub_issues} />
      </Section>
      <Section term="Depends on">
        <KeyList
          project={project}
          keys={task.depends_on}
          note={(key) => (waiting(key) ? "not done" : "done")}
        />
      </Section>
      <Section term="Blocks">
        {blocks ? <KeyList project={project} keys={blocks} /> : <span>…</span>}
      </Section>
    </>
  );
}

/** Every run of the task added up: how many, their machine time (and human wait), their cost. */
function Totals({ totals }: { totals: Detail["totals"] }) {
  if (!totals?.runs) return <span className="text-muted-foreground">Never run</span>;
  return (
    <dl aria-label="Run totals" className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5">
      <dt className="text-muted-foreground">Runs</dt>
      <dd className="font-mono">{totals.runs}</dd>
      <dt className="text-muted-foreground">Machine time</dt>
      <dd>
        <span className="font-mono">{formatDuration(totals.machine_seconds)}</span>
        {totals.human_wait_seconds > 0 && (
          <span className="text-xs text-muted-foreground">
            {" "}
            · human wait {formatDuration(totals.human_wait_seconds)}
          </span>
        )}
      </dd>
      <dt className="text-muted-foreground">Cost</dt>
      <dd>
        <TotalCost totals={totals} />
      </dd>
    </dl>
  );
}

export function TaskSidebar({ project, task }: { project: string; task: Detail }) {
  // the project's list: what this task blocks, and where it would join the queue
  const list = useQuery(tasksQuery(project)).data;
  return (
    <dl aria-label="About the task" className="flex min-w-0 flex-col">
      <Section term="State and queue place">
        <div className="flex flex-col gap-1">
          <TaskStateBadge state={task.state} />
          <QueuePlace project={project} task={task} list={list} />
        </div>
      </Section>
      {task.schedule && (
        <Section term="Schedule">
          <ScheduleFacts schedule={task.schedule} />
        </Section>
      )}
      <Section term="All runs">
        <Totals totals={task.totals} />
      </Section>
      <Section term="Labels">
        {task.labels.length === 0 ? (
          <None />
        ) : (
          <ul aria-label="Labels" className="flex flex-wrap gap-1">
            {task.labels.map((label) => (
              <li key={label} className="rounded-full border bg-card px-2 py-0.5 font-mono text-xs">
                {label}
              </li>
            ))}
          </ul>
        )}
      </Section>
      <Section term="Priority">
        <Priority task={task} />
      </Section>
      <Section term="Type">{task.type}</Section>
      <Section term="Complexity">{task.complexity}</Section>
      {/* an internal task has no tracker, so no parent, sub-issues or dependencies */}
      {!isInternalKey(task.key) && <Relations project={project} task={task} list={list} />}
    </dl>
  );
}
