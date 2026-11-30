import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { tasksQuery } from "@/api/task-queries";
import { followRowLink } from "@/components/data-table";
import { InFlightList } from "@/components/home/in-flight";
import { TaskLink } from "@/components/links";
import { ErrorState, Loading } from "@/components/states";
import { ROW } from "@/lib/finished";
import { HOLD_LABELS, HOLD_ORDER } from "@/lib/holds";

// A project Home's Flow (docs/spec/11-ui-and-notifications.md, Home): what runs (one row per task, with what its run
// does), what is up next in the scheduler's order (a task waiting only on tasks running or up next is there too, "after"
// them), and how many tasks are held, by why, each count leading to the Tasks page. No pool, cap or slot detail: a run
// asking for its slot back is running, and a task waiting for a slot is simply next.

type Task = Schemas["TaskOut"];
type Hold = Schemas["Hold"];

const SHOWN = 5;

interface Next {
  task: Task;
  after: string[]; // the tasks it waits on, all running or up next
}

/** Up next in start order, then the tasks waiting only on those or on running ones; and the rest held, by reason. */
function flowOf(tasks: readonly Task[]): { next: Next[]; held: Map<Hold | "other", number> } {
  const next: Next[] = tasks
    .filter((task) => task.queue === "next")
    .sort((a, b) => (a.position ?? 0) - (b.position ?? 0))
    .map((task) => ({ task, after: [] }));
  const moving = new Set(
    tasks
      .filter((t) => t.queue === "next" || t.queue === "running")
      .map((t) => t.key.toLowerCase()),
  );
  const held = new Map<Hold | "other", number>();
  for (const task of tasks.filter((t) => t.queue === "held")) {
    const reason = task.task_hold ?? task.hold ?? "other";
    const after = task.blocked_by;
    if (
      reason === "dependency" &&
      after.length > 0 &&
      after.every((k) => moving.has(k.toLowerCase()))
    ) {
      next.push({ task, after });
      continue;
    }
    held.set(reason, (held.get(reason) ?? 0) + 1);
  }
  return { next, held };
}

function NextRow({ entry, index, project }: { entry: Next; index: number; project: string }) {
  const { task, after } = entry;
  return (
    <li onClick={followRowLink} className={ROW}>
      <span className="w-4 shrink-0 text-right font-mono text-xs text-muted-foreground">
        {index + 1}
      </span>
      <span className="min-w-0 flex-1 truncate">{task.title || task.key}</span>
      <TaskLink project={project} taskKey={task.key} url={task.url} short row />
      {after.length > 0 && (
        <span className="text-xs text-muted-foreground">
          after{" "}
          {after.map((key, at) => (
            <span key={key}>
              {at > 0 && ", "}
              <TaskLink project={project} taskKey={key} short inline />
            </span>
          ))}
        </span>
      )}
      <span className="font-mono text-xs text-muted-foreground">
        {task.effective_priority ?? task.priority}
      </span>
    </li>
  );
}

function Held({ project, held }: { project: string; held: Map<Hold | "other", number> }) {
  const reasons = [...HOLD_ORDER, "other" as const].filter((reason) => held.has(reason));
  if (reasons.length === 0) return null;
  const total = [...held.values()].reduce((sum, count) => sum + count, 0);
  return (
    <p className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-sm">
      <span className="font-semibold">
        Held <span className="font-mono">{total}</span>:
      </span>
      {reasons.map((reason) => (
        <Link
          key={reason}
          to="/$project/tasks"
          params={{ project }}
          className="text-sage-ink hover:underline"
        >
          {held.get(reason)}{" "}
          {reason === "other" ? "not offered" : HOLD_LABELS[reason].toLowerCase()}
        </Link>
      ))}
    </p>
  );
}

function NextUp({ project }: { project: string }) {
  const tasks = useQuery(tasksQuery(project));
  if (tasks.isPending) return <Loading label="Loading what is up next…" />;
  if (tasks.isError) {
    return (
      <ErrorState message="Could not load what is up next." onRetry={() => void tasks.refetch()} />
    );
  }
  const { next, held } = flowOf(tasks.data);
  return (
    <>
      <section aria-labelledby="home-next-up" className="flex flex-col gap-2">
        <h3 id="home-next-up" className="text-base font-semibold">
          Next up <span className="font-mono text-sm font-bold">{next.length}</span>
        </h3>
        {next.length === 0 ? (
          <p className="text-sm text-muted-foreground">No task is ready.</p>
        ) : (
          <ol aria-label="Next up" className="flex flex-col rounded-md border bg-card py-1">
            {next.slice(0, SHOWN).map((entry, index) => (
              <NextRow key={entry.task.key} entry={entry} index={index} project={project} />
            ))}
          </ol>
        )}
      </section>
      <Held project={project} held={held} />
    </>
  );
}

/** The project's Flow: Running, Next up and Held. */
export function Flow({ project }: { project: string }) {
  return (
    <section aria-labelledby="home-flow" className="flex flex-col gap-3">
      <div className="flex items-baseline justify-between gap-3">
        <h2 id="home-flow" className="text-lg font-semibold">
          Flow
        </h2>
        <Link
          to="/$project/tasks"
          params={{ project }}
          className="text-sm text-sage-ink hover:underline"
        >
          Tasks
        </Link>
      </div>
      <InFlightList project={project} title="Running" />
      <NextUp project={project} />
    </section>
  );
}
