import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { RelativeTime } from "@/components/relative-time";
import { StatusBadge } from "@/components/runs/run-bits";
import { OUTCOME_LABELS } from "@/lib/run-status";
import { STATE_LABELS } from "@/lib/tasks-search";
import { cn } from "@/lib/utils";

// Pieces the Tasks page and a task's page share: the state badge, the last run, a task key's link.

type TaskState = Schemas["TaskState"];

const STATE_TONES: Record<TaskState, string> = {
  ready: "bg-status-passed",
  running: "bg-status-running",
  blocked: "bg-status-queued",
  planned: "bg-status-queued",
  needs_human: "bg-status-waiting",
  closed: "bg-status-queued",
};

export function TaskStateBadge({ state }: { state: TaskState }) {
  return (
    <span className="inline-flex items-center gap-1.5 text-sm whitespace-nowrap">
      <span
        aria-hidden="true"
        className={cn("size-2.5 shrink-0 rounded-full", STATE_TONES[state])}
      />
      {STATE_LABELS[state]}
    </span>
  );
}

/** A run of the task: its status (or how it ended), when, linking to its page. */
export function TaskRunLink({
  project,
  run,
}: {
  project: string;
  run: Pick<Schemas["TaskRun"], "id" | "status" | "outcome" | "created_at">;
}) {
  const ended = run.outcome ? (OUTCOME_LABELS[run.outcome] ?? run.outcome) : undefined;
  return (
    <Link
      to="/$project/runs/$runId"
      params={{ project, runId: run.id }}
      className="inline-flex flex-wrap items-center gap-2 text-sm hover:underline"
    >
      <StatusBadge run={run} />
      {ended && <span>{ended}</span>}
      <span className="text-muted-foreground">
        <RelativeTime value={run.created_at} />
      </span>
    </Link>
  );
}

/** A task key, linking to its page in fact. */
export function TaskKeyLink({
  project,
  taskKey,
  row = false,
}: {
  project: string;
  taskKey: string;
  /** The link of a list's row, which `j`/`k` move between. */
  row?: boolean;
}) {
  return (
    <Link
      data-row-link={row || undefined}
      to="/$project/tasks/$key"
      params={{ project, key: taskKey }}
      className="font-mono text-sm text-sage-ink hover:underline"
    >
      {taskKey}
    </Link>
  );
}

/** The task's page in its tracker, opened in a new tab. */
export function TrackerLink({ url, label = "Open in tracker" }: { url: string; label?: string }) {
  return (
    <a
      href={url}
      target="_blank"
      rel="noreferrer"
      className="text-sm text-sage-ink hover:underline"
    >
      {label} ↗
    </a>
  );
}
