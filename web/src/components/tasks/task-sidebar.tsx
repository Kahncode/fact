import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { tasksQuery, type Task } from "@/api/task-queries";
import { TaskLink } from "@/components/links";
import { None, Section } from "@/components/tasks/sidebar-section";
import { TaskStateBadge } from "@/components/tasks/task-bits";
import { TaskFields } from "@/components/tasks/task-fields";
import { ScheduleFacts } from "@/components/tasks/task-schedule";
import { TotalCost } from "@/components/tasks/task-totals";
import { formatDuration, taskRunSeconds } from "@/lib/format";
import { useNow } from "@/lib/use-now";
import { HOLD_LABELS, taskHold, taskHoldDetail } from "@/lib/holds";
import { optimisticQueue } from "@/lib/optimistic-queue";
import { isInternalKey } from "@/lib/task-key";
import { KeyValue } from "@/components/ui/key-value";
import { Tooltip } from "@/components/ui/tooltip";

type Detail = Schemas["TaskDetail"];

// A task page's sidebar, like a GitHub pull request's: sections separated by thin rules, each under a small muted
// heading, with only what fact controls or what is explicit (its state and place in the queue, fact's labels and
// fields, its runs added up, its relations); everything else is in the task tracker.

function same(a: string, b: string): boolean {
  return a.toLowerCase() === b.toLowerCase();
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
  if (task.queue === "not_ready") {
    return <span>{task.schedule ? "Waiting for its next fire" : "Not marked ready"}</span>;
  }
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
      {task.state !== "needs_human" && task.blocked_by.length > 0 && (
        <Section term="Waiting on">
          <KeyList project={project} keys={task.blocked_by} />
        </Section>
      )}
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
function Totals({ task }: { task: Detail }) {
  const now = useNow();
  const totals = task.totals;
  if (!totals?.runs) return <span className="text-muted-foreground">Never run</span>;
  // Wall time, as the page header counts it (the stored machine time moves only when a step ends).
  const machine = taskRunSeconds(task.runs, now);
  return (
    <KeyValue
      label="Run totals"
      rows={[
        { key: "Runs", value: totals.runs },
        {
          key: "Run time",
          mono: false,
          value: (
            <>
              <span className="font-mono">{formatDuration(machine)}</span>
              {totals.human_wait_seconds > 0 && (
                <span className="text-xs text-muted-foreground">
                  {" "}
                  · human wait {formatDuration(totals.human_wait_seconds)}
                </span>
              )}
            </>
          ),
        },
        { key: "Cost", mono: false, value: <TotalCost totals={totals} /> },
      ]}
    />
  );
}

export function TaskSidebar({ project, task }: { project: string; task: Detail }) {
  // the project's list: what this task blocks, and where it would join the queue
  const list = useQuery(tasksQuery(project)).data;
  return (
    <dl aria-label="About the task" className="flex min-w-0 flex-col">
      <Section term="State and queue place">
        <div className="flex flex-col gap-1">
          <TaskStateBadge task={task} />
          <QueuePlace project={project} task={task} list={list} />
        </div>
      </Section>
      {task.schedule && (
        <Section term="Schedule">
          <ScheduleFacts schedule={task.schedule} />
        </Section>
      )}
      <Section term="All runs">
        <Totals task={task} />
      </Section>
      {task.planned_by && (
        <Section term="Planned in">
          <Link
            to="/projects/$project/tasks/$key/plan"
            params={{ project, key: task.planned_by.task_key }}
            className="font-mono text-sage-ink hover:underline"
          >
            {task.planned_by.task_key}
          </Link>
        </Section>
      )}
      <TaskFields project={project} task={task} />
      {/* an internal task has no tracker, so no parent, sub-issues or dependencies */}
      {!isInternalKey(task.key) && <Relations project={project} task={task} list={list} />}
    </dl>
  );
}
