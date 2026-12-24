import { useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { DetailHeader, Figure } from "@/components/detail-header";
import { Icon } from "@/components/icons";
import { PullRequestLink, TaskOriginKey } from "@/components/links";
import { Markdown } from "@/components/markdown";
import { TaskNeedsYou } from "@/components/needs-you/task-needs";
import { Loading } from "@/components/states";
import { DropForm } from "@/components/tasks/drop-task";
import { RunNowForm } from "@/components/tasks/run-now-form";
import { useTaskPageActions } from "@/components/tasks/use-task-page-actions";
import { TaskRuns } from "@/components/tasks/task-runs";
import { TaskSidebar } from "@/components/tasks/task-sidebar";
import { useRunNow } from "@/components/tasks/use-run-now";
import { StatusChip } from "@/components/ui/chip";
import { CopyButton } from "@/components/ui/copy-button";
import { Heading, HeadingCount } from "@/components/ui/heading";
import { CARD } from "@/components/ui/surface";
import { formatDuration, formatUsd, taskRunSeconds } from "@/lib/format";
import { openPullRequests } from "@/lib/pull-requests";
import { taskStatus } from "@/lib/task-status";
import { useNow } from "@/lib/use-now";
import { cn } from "@/lib/utils";

type Detail = Schemas["TaskDetail"];

// A task's page (docs/spec/ui-tasks.md, Task detail: Task detail), laid out like a GitHub pull
// request: a full-width header (`DetailHeader`, as a run's page: the key over the title, its state and its runs' time
// and cost, the actions at its right; priority, type and complexity are in the sidebar), a thin rule, then the main
// column (what it needs from a person, its open PR, its description shown whole as the tracker has it, never parsed,
// and every run of it) beside a sidebar of what fact controls or what is explicit. Everything else, editing included,
// happens in the task tracker.

/** Its runs added up, as the run page's figures: machine time and known cost, once it has a run. */
function Totals({ task, now }: { task: Detail; now: Date }) {
  const totals = task.totals;
  if (!totals?.runs) return null;
  const seconds = taskRunSeconds(task.runs, now);
  return (
    <>
      <Figure label="Run time" icon="time">
        {formatDuration(seconds)}
      </Figure>
      <Figure label="Total cost" icon="cost">
        {formatUsd(totals.cost_usd)}
        {totals.cost_unknown_steps > 0 && <span className="text-muted-foreground">+?</span>}
      </Figure>
    </>
  );
}

/** The task's one state, the same as its row in the Tasks list shows (Planning while a planning run is open). */
function TaskStateChip({ task }: { task: Detail }) {
  const status = taskStatus(task);
  return <StatusChip status={status.tone}>{status.label}</StatusChip>;
}

function Header({
  project,
  task,
  note,
  now,
}: {
  project: string;
  task: Detail;
  note: ReactNode;
  now: Date;
}) {
  const runNow = useRunNow(project, task);
  const [dropping, setDropping] = useState(false);
  const closeDrop = () => {
    setDropping(false);
  };
  const { actions, more } = useTaskPageActions({
    project,
    task,
    runNow,
    onDrop: () => {
      runNow.close();
      setDropping(true);
    },
  });
  return (
    <DetailHeader
      above={<TaskOriginKey taskKey={task.key} url={task.url} />}
      title={task.title || task.key}
      actions={actions}
      more={more}
      below={
        <>
          <RunNowForm runNow={runNow} />
          {dropping && task.state !== "closed" && (
            <DropForm
              project={project}
              taskKey={task.key}
              onDone={closeDrop}
              onCancel={closeDrop}
            />
          )}
          {note}
        </>
      }
      facts={
        <>
          <TaskStateChip task={task} />
          <Totals task={task} now={now} />
        </>
      }
    />
  );
}

function OpenPullRequests({ task }: { task: Detail }) {
  const prs = openPullRequests(task.runs);
  if (prs.length === 0) return null;
  return (
    <p className={cn(CARD, "flex flex-wrap items-center gap-3 p-3 text-sm")}>
      <span className="font-medium">Open pull request</span>
      {prs.map((pr) => (
        <PullRequestLink key={pr.url} pr={pr} withRepo />
      ))}
    </p>
  );
}

/** Only the task tracker holds it: shown while fact's copy of the task is, before the live read arrives. */
function FromTracker({ what }: { what: string }) {
  return <Loading label={`Reading ${what}…`} />;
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
    <section aria-label="Description" className={cn(CARD, "overflow-hidden")}>
      <div className="flex items-center justify-between gap-2 border-b bg-paper-sunken/50 px-4 py-1.5">
        <Heading level="label" as="h2">
          Description
        </Heading>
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
      <Header project={project} task={task} note={note} now={now} />
      {/* The main column, then the sidebar at its right from 1280 px (under it below; the narrow layout's Details card). */}
      <div className="grid gap-8 xl:grid-cols-[minmax(0,1fr)_296px]">
        <div className="flex min-w-0 flex-col gap-6">
          {!placeholder && <TaskNeedsYou project={project} task={task} />}
          <OpenPullRequests task={task} />
          <Description task={task} placeholder={placeholder} />
          <section aria-label="Runs" className="flex flex-col gap-2">
            <Heading level="section" className="flex items-center gap-2">
              <Icon name="runs" className="text-ink-muted" />
              Runs
              {!placeholder && <HeadingCount value={task.runs.length} />}
            </Heading>
            {placeholder ? (
              <Loading label="Loading its runs…" />
            ) : (
              <TaskRuns project={project} runs={task.runs} now={now} />
            )}
          </section>
        </div>
        <aside className="flex min-w-0 flex-col gap-2 lg:border-t lg:pt-4 xl:border-t-0 xl:pt-0">
          <Heading level="section" className="lg:hidden">
            Details
          </Heading>
          <div className="max-lg:rounded-md max-lg:border max-lg:bg-card max-lg:px-4 max-lg:py-3">
            <TaskSidebar project={project} task={task} />
          </div>
        </aside>
      </div>
    </div>
  );
}
