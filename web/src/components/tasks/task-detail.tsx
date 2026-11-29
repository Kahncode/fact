import { Link, useNavigate } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { canMarkReady, canRunNow, useMarkReady, useStartRun } from "@/api/task-queries";
import { Icon } from "@/components/icons";
import { PullRequestLink } from "@/components/links";
import { Markdown } from "@/components/markdown";
import { TaskRuns } from "@/components/tasks/task-runs";
import { TaskSidebar } from "@/components/tasks/task-sidebar";
import { Button } from "@/components/ui/button";
import { openPullRequests } from "@/lib/pull-requests";
import { useNow } from "@/lib/use-now";

type Detail = Schemas["TaskDetail"];

// A task's page (docs/spec/11-ui-and-notifications.md, Pages, refined: Task detail), laid out like a GitHub issue:
// the title, what it needs from a person, its open PR and its actions on top; then its description, shown whole as
// the tracker has it (never parsed: its structure differs per project), and every run of it; the sidebar holds what
// fact controls or what is explicit. Everything else, editing included, happens in the task tracker.

function runNowHint(task: Detail): string | undefined {
  if (canRunNow(task)) return undefined;
  if (task.blocked_by.length > 0) return `Waits on ${task.blocked_by.join(", ")}`;
  return "Mark the task ready first";
}

function Actions({ project, task }: { project: string; task: Detail }) {
  const navigate = useNavigate();
  const start = useStartRun(project);
  const ready = useMarkReady(project);
  const going = task.runs.find((run) => run.status !== "finished");
  const error = start.error ?? ready.error;
  const hint = going ? undefined : runNowHint(task);
  return (
    <div className="flex flex-col items-start gap-1 sm:items-end">
      <div className="flex flex-wrap gap-2">
        {going ? (
          <Button asChild>
            <Link to="/$project/runs/$runId" params={{ project, runId: going.id }}>
              <Icon name="runs" />
              Go to the run
            </Link>
          </Button>
        ) : (
          <Button
            disabled={!canRunNow(task) || start.isPending}
            onClick={() => {
              start.mutate(task.key, {
                onSuccess: (started) =>
                  void navigate({
                    to: "/$project/runs/$runId",
                    params: { project, runId: started.run_id },
                  }),
              });
            }}
          >
            Run now
          </Button>
        )}
        {canMarkReady(task) && (
          <Button
            variant="outline"
            disabled={ready.isPending}
            onClick={() => {
              ready.mutate(task.key);
            }}
          >
            Mark ready
          </Button>
        )}
        {task.url && (
          <Button variant="outline" asChild>
            <a href={task.url} target="_blank" rel="noreferrer">
              Open in task tracker
              <Icon name="external" />
            </a>
          </Button>
        )}
      </div>
      {hint && <span className="text-sm text-muted-foreground">{hint}</span>}
      {error && (
        <p role="alert" className="text-sm text-status-failed">
          {error.message}
        </p>
      )}
    </div>
  );
}

/** What the task needs from a person, from what fact knows: the open question of its latest run, or why it is held. */
function NeedsCallout({ project, task }: { project: string; task: Detail }) {
  const held = task.state === "needs_human" || task.hold === "needs_human";
  if (!task.needs && !held) return null;
  const runId = task.needs?.run_id;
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
      {!task.needs && (
        <p className="reading">
          {task.hold === "needs_human" && task.hold_detail
            ? task.hold_detail
            : "It carries fact:needs-human: remove the label in the task tracker, or start it with Run now."}
        </p>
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

function Header({ project, task }: { project: string; task: Detail }) {
  const prs = openPullRequests(task.runs);
  return (
    <div className="flex flex-col gap-3">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex min-w-0 flex-col gap-1">
          <h1 className="text-3xl font-semibold wrap-anywhere">{task.title || task.key}</h1>
          <code className="text-sm text-muted-foreground">{task.key}</code>
        </div>
        <Actions project={project} task={task} />
      </div>
      {prs.length > 0 && (
        <p className="flex flex-wrap items-center gap-3 rounded-md border bg-card px-3 py-2 text-sm">
          <span className="font-medium">Open pull request</span>
          {prs.map((pr) => (
            <PullRequestLink key={pr.url} pr={pr} withRepo />
          ))}
        </p>
      )}
    </div>
  );
}

export function TaskDetail({ project, task }: { project: string; task: Detail }) {
  const now = useNow();
  return (
    <div className="flex flex-col gap-6">
      <NeedsCallout project={project} task={task} />
      <Header project={project} task={task} />
      {/* Like a GitHub issue: the main column, then the sidebar at its right from 1280 px (under it below). */}
      <div className="grid gap-8 xl:grid-cols-[minmax(0,1fr)_18rem]">
        <div className="flex min-w-0 flex-col gap-6">
          <section aria-label="Description">
            {task.body.trim() ? (
              <Markdown text={task.body} reading={false} className="rounded-md border bg-card p-4" />
            ) : (
              <p className="text-sm text-muted-foreground">No description.</p>
            )}
          </section>
          <section aria-label="Runs" className="flex flex-col gap-2">
            <h2 className="flex items-center gap-2 text-lg font-semibold">
              <Icon name="runs" className="text-ink-muted" />
              Runs
            </h2>
            <TaskRuns project={project} runs={task.runs} now={now} />
          </section>
        </div>
        <aside>
          <TaskSidebar project={project} task={task} />
        </aside>
      </div>
    </div>
  );
}
