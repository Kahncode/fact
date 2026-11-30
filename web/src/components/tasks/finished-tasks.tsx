import { useQueries, useQuery } from "@tanstack/react-query";
import { useState } from "react";

import type { Schemas } from "@/api/client";
import { finishedTasksQuery } from "@/api/home-queries";
import { projectsQuery } from "@/api/queries";
import { followRowLink } from "@/components/data-table";
import { RangeSwitch } from "@/components/insights/range-switch";
import { TaskLink } from "@/components/links";
import { RelativeTime } from "@/components/relative-time";
import { ErrorState, Loading } from "@/components/states";
import { Tooltip } from "@/components/ui/tooltip";
import {
  FINISHED_WINDOWS,
  ROW,
  WINDOW_LABELS,
  windowStart,
  type FinishedWindow,
} from "@/lib/finished";
import { apiDate, formatDuration, formatUsd } from "@/lib/format";

// Finished (docs/spec/11-ui-and-notifications.md, Home): the tasks their tracker closed in a window (today, the last 3
// or 7 UTC days, today included), of one project or every one, newest first. Each row says how it closed (merged,
// completed, not planned) and what its runs took: machine time, never wall time, and the known cost ("+?" when some
// agent step's is unknown).

type Task = Schemas["TaskOut"];

const REASONS: Record<string, string> = {
  completed: "Completed",
  not_planned: "Not planned",
  duplicate: "Duplicate",
};

/** How the task closed: merged when its last run's PRs were, else its tracker's close reason. */
function outcome(task: Task): string {
  if (task.last_run?.prs?.some((pr) => pr.state === "merged")) return "Merged";
  return task.close_reason ? (REASONS[task.close_reason] ?? task.close_reason) : "Closed";
}

interface Finished {
  project: string;
  task: Task;
}

function closedAt(task: Task): number {
  return task.closed_at ? apiDate(task.closed_at).getTime() : 0;
}

function Row({ entry, across }: { entry: Finished; across: boolean }) {
  const { task, project } = entry;
  const totals = task.totals;
  return (
    <li onClick={followRowLink} className={ROW}>
      <TaskLink project={project} taskKey={task.key} url={task.url} short row />
      <span className="min-w-0 flex-1 truncate">{task.title || task.key}</span>
      {across && <span className="text-xs text-muted-foreground">{project}</span>}
      <span className="text-xs">{outcome(task)}</span>
      {totals && totals.runs > 0 && (
        <Tooltip content="Machine time and cost of its runs">
          <span tabIndex={0} className="font-mono text-xs whitespace-nowrap text-muted-foreground">
            {formatDuration(totals.machine_seconds)} · {formatUsd(totals.cost_usd)}
            {totals.cost_unknown_steps > 0 && "+?"}
          </span>
        </Tooltip>
      )}
      {task.closed_at && (
        <span className="text-xs whitespace-nowrap text-muted-foreground">
          <RelativeTime value={task.closed_at} />
        </span>
      )}
    </li>
  );
}

function useFinished(projects: readonly string[], since: Date) {
  return useQueries({
    queries: projects.map((project) => finishedTasksQuery(project, since)),
    combine: (lists) => ({
      pending: lists.some((list) => list.isPending),
      error: lists.some((list) => list.isError),
      refetch: () => {
        for (const list of lists) void list.refetch();
      },
      rows: lists
        .flatMap((list, index) =>
          (list.data ?? []).map((task) => ({ project: projects[index] ?? "", task })),
        )
        .sort((a, b) => closedAt(b.task) - closedAt(a.task)),
    }),
  });
}

/**
 * The tasks finished in the window, of `project` or, without it, of every project (each row then names its project).
 * The window is the caller's when it passes `window` and `onWindowChange`, else the list keeps its own (today first).
 */
export function FinishedTasks({
  project,
  window: shown,
  onWindowChange,
}: {
  project?: string | undefined;
  window?: FinishedWindow | undefined;
  onWindowChange?: ((window: FinishedWindow) => void) | undefined;
}) {
  const [own, setOwn] = useState<FinishedWindow>("1d");
  const window = shown ?? own;
  const projects = useQuery({ ...projectsQuery, enabled: !project });
  const names = project ? [project] : (projects.data ?? []).map((known) => known.name);
  const finished = useFinished(names, windowStart(window, new Date()));
  return (
    <section aria-labelledby="finished-tasks" className="flex flex-col gap-3">
      <div className="flex flex-wrap items-baseline justify-between gap-3">
        <h2 id="finished-tasks" className="text-lg font-semibold">
          Finished <span className="font-mono text-base font-bold">{finished.rows.length}</span>
        </h2>
        <RangeSwitch
          label="Finished in"
          options={FINISHED_WINDOWS}
          labels={WINDOW_LABELS}
          value={window}
          onChange={onWindowChange ?? setOwn}
        />
      </div>
      {(finished.pending || (!project && projects.isPending)) && (
        <Loading label="Loading the finished tasks…" />
      )}
      {finished.error && (
        <ErrorState message="Could not load the finished tasks." onRetry={finished.refetch} />
      )}
      {!finished.pending && !finished.error && finished.rows.length === 0 && (
        <p className="text-muted-foreground">No task finished in this window.</p>
      )}
      {finished.rows.length > 0 && (
        <ul aria-label="Finished" className="flex flex-col rounded-md border bg-card py-1">
          {finished.rows.map((entry) => (
            <Row key={`${entry.project}:${entry.task.key}`} entry={entry} across={!project} />
          ))}
        </ul>
      )}
    </section>
  );
}
