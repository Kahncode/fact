import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { DetailHeader, Figure } from "@/components/detail-header";
import { Icon } from "@/components/icons";
import { PullRequestLink, TaskLink } from "@/components/links";
import { Markdown } from "@/components/markdown";
import { TaskNeedsYou } from "@/components/needs-you/task-needs";
import { TaskPageActions } from "@/components/tasks/task-actions";
import { TaskRuns } from "@/components/tasks/task-runs";
import { TaskSidebar } from "@/components/tasks/task-sidebar";
import { StatusChip } from "@/components/ui/chip";
import { CopyButton } from "@/components/ui/copy-button";
import { formatDuration, formatUsd } from "@/lib/format";
import { openPullRequests } from "@/lib/pull-requests";
import { STATE_LABELS, STATE_TONES } from "@/lib/tasks-search";
import { useNow } from "@/lib/use-now";

type Detail = Schemas["TaskDetail"];

// A task's page (docs/spec/11-ui-and-notifications.md, Pages, refined: Task detail), laid out like a GitHub pull
// request: a full-width header (`DetailHeader`, as a run's page: the key over the title, its state and its runs' time
// and cost, the actions at its right; priority, type and complexity are in the sidebar), a thin rule, then the main
// column (what it needs from a person, its open PR, its description shown whole as the tracker has it, never parsed,
// and every run of it) beside a sidebar of what fact controls or what is explicit. Everything else, editing included,
// happens in the task tracker.

/** Its runs added up, as the run page's figures: machine time and known cost, once it has a run. */
function Totals({ totals }: { totals: Detail["totals"] }) {
  if (!totals?.runs) return null;
  return (
    <>
      <Figure label="Machine time" icon="time">
        {formatDuration(totals.machine_seconds)}
      </Figure>
      <Figure label="Total cost" icon="cost">
        {formatUsd(totals.cost_usd)}
        {totals.cost_unknown_steps > 0 && <span className="text-muted-foreground">+?</span>}
      </Figure>
    </>
  );
}

/** "needs human" as a chip says it: "Needs human". */
function capitalized(words: string): string {
  return words.charAt(0).toUpperCase() + words.slice(1);
}

function Header({ project, task, note }: { project: string; task: Detail; note: ReactNode }) {
  return (
    <DetailHeader
      above={<TaskLink project={project} taskKey={task.key} url={task.url} />}
      title={task.title || task.key}
      actions={<TaskPageActions project={project} task={task} />}
      below={note}
      facts={
        <>
          <StatusChip status={STATE_TONES[task.state]}>
            {capitalized(STATE_LABELS[task.state])}
          </StatusChip>
          <Totals totals={task.totals} />
        </>
      }
    />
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
      <div className="flex items-center justify-between gap-2 border-b bg-paper-sunken/50 px-4 py-1.5">
        <h2 className="font-sans text-sm font-medium text-muted-foreground">Description</h2>
        {!placeholder && task.body.trim() && (
          <CopyButton text={task.body} label="Copy the description" />
        )}
      </div>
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
          {!placeholder && <TaskNeedsYou project={project} task={task} />}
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
