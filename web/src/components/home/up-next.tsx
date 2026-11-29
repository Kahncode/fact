import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { upNextQuery } from "@/api/home-queries";
import { ErrorState, Loading } from "@/components/states";

// Home's "Up next" (docs/spec/11-ui-and-notifications.md, Home): the ready tasks in the order the scheduler would
// start them, each with why it waits, if it does.

const SHOWN = 5;

const HOLDS: Record<Schemas["Hold"], string> = {
  paused: "Project paused",
  needs_human: "Needs a person",
  dependency: "Waits on a dependency",
  parent: "Parent not ready",
  failure_cap: "Failed too often",
  cap: "Runner pool full",
  usage: "Usage limit",
  incompatible: "Incompatible fact version",
};

function Row({ planned, across }: { planned: Schemas["PlannedTask"]; across: boolean }) {
  const { task, hold } = planned;
  return (
    <li className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 px-3 py-1.5 text-sm">
      <Link
        to="/$project/tasks/$key"
        params={{ project: task.project, key: task.task_key }}
        className="font-mono hover:underline"
      >
        {task.task_key}
      </Link>
      {across && <span className="text-xs text-muted-foreground">{task.project}</span>}
      <span className="text-xs text-muted-foreground">{task.effective_priority}</span>
      <span
        className={hold ? "ml-auto text-status-waiting" : "ml-auto text-status-running"}
        title={planned.detail || undefined}
      >
        {hold ? HOLDS[hold] : "Starts next"}
      </span>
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
