import { Link } from "@tanstack/react-router";
import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { runNowBlocker } from "@/api/task-queries";
import { Icon } from "@/components/icons";
import { PullRequestLink } from "@/components/links";
import { RelativeTime } from "@/components/relative-time";
import { Markdown } from "@/components/markdown";
import { TaskPageActions } from "@/components/tasks/task-actions";
import { Priority, TaskRunLink, TaskStateBadge } from "@/components/tasks/task-bits";
import { TaskRuns } from "@/components/tasks/task-runs";
import { TaskSidebar } from "@/components/tasks/task-sidebar";
import { taskHold } from "@/lib/holds";
import { openPullRequests } from "@/lib/pull-requests";
import { useNow } from "@/lib/use-now";

type Detail = Schemas["TaskDetail"];

// A task's page (docs/spec/11-ui-and-notifications.md, Pages, refined: Task detail), laid out like a GitHub pull
// request: a full-width header (the title and key, one line of meta, the actions at its right), a thin rule, then the
// main column (what it needs from a person, its open PR, its description shown whole as the tracker has it, never
// parsed, and every run of it) beside a sidebar of what fact controls or what is explicit. Everything else, editing
// included, happens in the task tracker.

/** How a person releases the hold, by what can start it now: Run now only when it is on. */
function releaseText(task: Detail, blocker: string | undefined): string {
  const label = task.labels.some((l) => l.toLowerCase() === "fact:needs-human");
  if (blocker) {
    return label
      ? "It carries fact:needs-human: remove the label in the task tracker to release it."
      : "It waits for a person.";
  }
  return label
    ? "It carries fact:needs-human: remove the label in the task tracker, or start it with Run now."
    : "Start it with Run now.";
}

/** What the task needs from a person, from what fact knows: the open question of its latest run, or why it is held. */
function NeedsCallout({ project, task }: { project: string; task: Detail }) {
  const held = task.state === "needs_human" || taskHold(task) === "needs_human";
  if (!task.needs && !held) return null;
  const runId = task.needs?.run_id;
  const going = task.runs.some((run) => run.status !== "finished");
  const blocker = going ? undefined : runNowBlocker(task);
  return (
    <section
      aria-label="Needs you"
      className="flex flex-col gap-1 rounded-md border border-status-waiting/60 bg-status-waiting/10 px-4 py-3 text-sm wrap-anywhere"
    >
      <h2 className="flex items-center gap-2 font-sans text-base font-semibold">
        <Icon name="gate" />
        {task.needs?.title ?? "This task waits for a person"}
      </h2>
      {task.needs?.body && <p className="reading whitespace-pre-wrap">{task.needs.body}</p>}
      {!task.needs && <p className="reading">{releaseText(task, blocker)}</p>}
      {blocker && (
        <p className="reading font-medium">Run now cannot start it yet: {blocker.toLowerCase()}.</p>
      )}
      {runId && (
        <Link
          to="/$project/runs/$runId"
          params={{ project, runId }}
          className="self-start text-sage-ink hover:underline"
        >
          Open the run
        </Link>
      )}
    </section>
  );
}

function Dot() {
  return (
    <span aria-hidden="true" className="text-muted-foreground">
      ·
    </span>
  );
}

/** Its run going (the state badge already says it runs), or how its last run ended. */
function LastRun({ project, run }: { project: string; run: NonNullable<Detail["last_run"]> }) {
  if (run.status === "finished") {
    return (
      <span className="inline-flex items-center gap-1">
        <span className="text-muted-foreground">Last run</span>
        <TaskRunLink project={project} run={run} />
      </span>
    );
  }
  return (
    <Link
      to="/$project/runs/$runId"
      params={{ project, runId: run.id }}
      className="text-sage-ink hover:underline"
    >
      Run started <RelativeTime value={run.created_at} />
    </Link>
  );
}

/** One line of what the task is: its state, priority, type and complexity, and its last run. */
function Meta({ project, task }: { project: string; task: Detail }) {
  return (
    <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-sm">
      <span className="rounded-full border bg-card px-2.5 py-0.5">
        <TaskStateBadge state={task.state} />
      </span>
      <span>
        <span className="text-muted-foreground">Priority </span>
        <Priority task={task} />
      </span>
      <Dot />
      <span>{task.type}</span>
      <Dot />
      <span>{task.complexity}</span>
      {task.last_run && (
        <>
          <Dot />
          <LastRun project={project} run={task.last_run} />
        </>
      )}
    </div>
  );
}

function Header({ project, task, note }: { project: string; task: Detail; note: ReactNode }) {
  return (
    <header className="flex flex-wrap items-start justify-between gap-4 border-b pb-4">
      <div className="flex min-w-0 flex-1 flex-col gap-2">
        <h1 className="text-3xl font-semibold wrap-anywhere">
          {task.title || task.key}{" "}
          <span className="font-mono text-xl font-normal text-muted-foreground">{task.key}</span>
        </h1>
        <Meta project={project} task={task} />
        {note}
      </div>
      <TaskPageActions project={project} task={task} />
    </header>
  );
}

function OpenPullRequests({ task }: { task: Detail }) {
  const prs = openPullRequests(task.runs);
  if (prs.length === 0) return null;
  return (
    <p className="flex flex-wrap items-center gap-3 rounded-md border bg-card px-3 py-2 text-sm">
      <span className="font-medium">Open pull request</span>
      {prs.map((pr) => (
        <PullRequestLink key={pr.url} pr={pr} withRepo />
      ))}
    </p>
  );
}

/** Only the task tracker holds it: shown while fact's copy of the task is, before the live read arrives. */
function FromTracker({ what }: { what: string }) {
  return <p className="animate-pulse p-4 text-sm text-muted-foreground">Reading {what}…</p>;
}

/**
 * The description, whole, in a box filling the main column, as a pull request's body. `placeholder`: the page shows
 * fact's copy of the task, which has no description.
 */
export function Description({
  task,
  placeholder = false,
}: {
  task: Detail;
  placeholder?: boolean;
}) {
  return (
    <section aria-label="Description" className="overflow-hidden rounded-md border bg-card">
      <h2 className="border-b bg-paper-sunken/50 px-4 py-2 font-sans text-sm font-medium text-muted-foreground">
        Description
      </h2>
      {placeholder ? (
        <FromTracker what="the description from the task tracker" />
      ) : task.body.trim() ? (
        <Markdown text={task.body} reading={false} className="p-4" />
      ) : (
        <p className="p-4 text-sm text-muted-foreground">No description.</p>
      )}
    </section>
  );
}

/**
 * `placeholder`: `task` is fact's copy (the mirror's row) while the live read is on its way, so what only the tracker
 * holds says it is being read; `note` is the live read's status (`LiveQuery`).
 */
export function TaskDetail({
  project,
  task,
  placeholder = false,
  note = null,
}: {
  project: string;
  task: Detail;
  placeholder?: boolean;
  note?: ReactNode;
}) {
  const now = useNow();
  return (
    <div className="flex flex-col gap-6">
      <Header project={project} task={task} note={note} />
      {/* The main column, then the sidebar at its right from 1280 px (under it below). */}
      <div className="grid gap-8 xl:grid-cols-[minmax(0,1fr)_296px]">
        <div className="flex min-w-0 flex-col gap-6">
          {!placeholder && <NeedsCallout project={project} task={task} />}
          <OpenPullRequests task={task} />
          <Description task={task} placeholder={placeholder} />
          <section aria-label="Runs" className="flex flex-col gap-2">
            <h2 className="flex items-center gap-2 text-lg font-semibold">
              <Icon name="runs" className="text-ink-muted" />
              Runs
              {!placeholder && (
                <span className="font-mono text-sm font-bold text-muted-foreground">
                  {task.runs.length}
                </span>
              )}
            </h2>
            {placeholder ? (
              <p className="animate-pulse text-sm text-muted-foreground">Reading its runs…</p>
            ) : (
              <TaskRuns project={project} runs={task.runs} now={now} />
            )}
          </section>
        </div>
        <aside className="min-w-0 border-t pt-4 xl:border-t-0 xl:pt-0">
          <TaskSidebar project={project} task={task} />
        </aside>
      </div>
    </div>
  );
}
