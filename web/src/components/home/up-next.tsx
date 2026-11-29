import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { upNextQuery } from "@/api/home-queries";
import { TaskLink } from "@/components/links";
import { ErrorState, Loading } from "@/components/states";
import { HOLD_LABELS } from "@/lib/holds";
import { Tooltip } from "@/components/ui/tooltip";

// Home's "Up next" (docs/spec/11-ui-and-notifications.md, Home): the ready tasks in the order the scheduler would
// start them, each with why it waits, if it does.

const SHOWN = 5;

function Row({ planned, across }: { planned: Schemas["PlannedTask"]; across: boolean }) {
  const { task, hold } = planned;
  return (
    <li className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 px-3 py-1.5 text-sm">
      <TaskLink project={task.project} taskKey={task.task_key} />
      {across && <span className="text-xs text-muted-foreground">{task.project}</span>}
      <span className="text-xs text-muted-foreground">{task.effective_priority}</span>
      <Tooltip content={planned.detail}>
        <span
          tabIndex={0}
          className={hold ? "ml-auto text-status-waiting" : "ml-auto text-status-running"}
        >
          {hold ? HOLD_LABELS[hold] : "Starts next"}
        </span>
      </Tooltip>
    </li>
  );
}

export function UpNext({ project }: { project?: string | undefined }) {
  const tasks = useQuery(upNextQuery);
  const shown = (tasks.data ?? [])
    .filter((planned) => !project || planned.task.project === project)
    .slice(0, SHOWN);
  return (
    <section aria-labelledby="home-up-next" className="flex flex-col gap-3">
      <div className="flex items-baseline justify-between gap-3">
        <h2 id="home-up-next" className="text-lg font-semibold">
          Up next
        </h2>
        {project && (
          <Link
            to="/$project/tasks"
            params={{ project }}
            className="text-sm text-sage-ink hover:underline"
          >
            All tasks
          </Link>
        )}
      </div>
      {tasks.isPending && <Loading label="Loading what is up next…" />}
      {tasks.isError && (
        <ErrorState
          message="Could not load what is up next."
          onRetry={() => void tasks.refetch()}
        />
      )}
      {tasks.data && shown.length === 0 && (
        <p className="text-muted-foreground">No task is ready.</p>
      )}
      {shown.length > 0 && (
        <ol aria-label="Up next" className="flex flex-col rounded-md border bg-card py-1">
          {shown.map((planned) => (
            <Row
              key={`${planned.task.project}:${planned.task.task_key}`}
              planned={planned}
              across={!project}
            />
          ))}
        </ol>
      )}
    </section>
  );
}
