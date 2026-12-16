import { Link } from "@tanstack/react-router";

import type { Decision } from "@/components/needs-you/gate";
import {
  gateOf,
  gateStage,
  INFORMS,
  lookOf,
  type Notification,
  type RunDetail,
} from "@/components/inbox/model";
import { failedStep, MESSAGE_IN_CARD, needOf } from "@/components/needs-you/need";
import { NeedsYou } from "@/components/needs-you/needs-you";
import { FiledActions } from "@/components/inbox/filed-actions";
import { NotificationTypeIcon } from "@/components/inbox/notification-type-icon";
import { TaskContext } from "@/components/inbox/task-context";
import { Icon } from "@/components/icons";
import { PullRequestLink } from "@/components/links";
import { LinkifiedText } from "@/components/linkified-text";
import { RelativeTime } from "@/components/relative-time";
import { Heading } from "@/components/ui/heading";
import { StatusDot } from "@/components/ui/status-dot";
import { Callout } from "@/components/ui/callout";
import { Markdown } from "@/components/markdown";
import { CARD } from "@/components/ui/surface";
import { runState, runStatus } from "@/lib/run-status";
import { scopeOf, TaskTextScopeContext } from "@/lib/task-text-scope";
import { useFillHeight } from "@/lib/use-fill-height";
import { cn } from "@/lib/utils";

export interface PaneProps {
  item: Notification;
  run: RunDetail | undefined;
  project: string | undefined;
  note: string;
  onNote: (note: string) => void;
  onDecide: (decision: Decision) => void;
  answering: Decision | undefined;
  error: string | undefined;
  /** Whether the gate's Stop form is open (`x`), and its setter. */
  stopping: boolean;
  onStopping: (open: boolean) => void;
}

/** The stage and attempt the item is about: its gate's, else the run's latest step's. */
function stageOf(item: Notification, run: RunDetail | undefined) {
  const gate = gateOf(item);
  const fromGate = gate ? gateStage(gate) : undefined;
  const latest = run?.steps.at(-1);
  const at = fromGate ?? (latest && { stage: latest.stage_id, attempt: latest.attempt });
  if (!at) return undefined;
  const label = run?.manifest?.find((stage) => stage.id === at.stage)?.label ?? at.stage;
  return { label, attempt: at.attempt };
}

/** The notification types whose message the Needs you card writes its own way. */
const SHOWN_BY_CARD = new Set(["gate_waiting", "prs_ready", "task_held"]);

/** A filed task's headings read as its text: the card's own title is the item's. */
const PLAIN_HEADINGS =
  "[&_h1]:text-sm [&_h1]:font-medium [&_h2]:text-sm [&_h2]:font-medium [&_h3]:text-sm [&_h3]:font-medium";

/** A filed task's first lines: their blank lines are gone, and a rule right under a line would make it a heading. */
function filedText(body: string): string {
  return body.replace(/\n-{3,}\n/g, "\n\n---\n\n");
}

/**
 * What is asked: its notification type, stage, attempt and age, the question or message, and the reply or the
 * notification type's actions (a filed idea's or planned task's Plan and Drop, `FiledActions`).
 */
function Asked(props: PaneProps) {
  const { item, run, project, note, onNote, onDecide, answering, error, stopping, onStopping } =
    props;
  const open = item.resolved_at === null;
  const asks = open && !INFORMS.has(item.notification_type);
  const at = stageOf(item, run);
  const filed = item.notification_type === "task_filed";
  // the card shows a gate's question, a review's reasons and a hold's why itself, and a problem's message as sent
  const inCard =
    SHOWN_BY_CARD.has(item.notification_type) ||
    (asks && project !== undefined && MESSAGE_IN_CARD.has(item.notification_type));
  const message = inCard ? "" : item.body.trim();
  return (
    <section aria-label="What is asked" className="flex min-w-0 flex-col gap-3">
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
        <span className="inline-flex items-center gap-1.5 font-medium text-ink">
          <NotificationTypeIcon item={item} className="size-5" />
          {lookOf(item).label}
        </span>
        {at && <span>· {at.label}</span>}
        {at && <span>· attempt {at.attempt}</span>}
        <span>
          · <RelativeTime value={item.created_at} />
        </span>
      </p>
      <Heading level="section" className="reading wrap-anywhere">
        <LinkifiedText text={item.title} />
      </Heading>
      {item.run_id && project && <RunLinks item={item} run={run} project={project} />}
      {(message || filed) && (
        <Callout icon={null}>
          <div className="flex flex-col gap-3">
            {filed ? (
              <Markdown text={filedText(message)} project={project} className={PLAIN_HEADINGS} />
            ) : (
              <p className="reading whitespace-pre-wrap">
                <LinkifiedText text={message} />
              </p>
            )}
            {filed && project && item.task_key && (
              <FiledActions project={project} taskKey={item.task_key} />
            )}
          </div>
        </Callout>
      )}
      {asks && (
        <NeedsYou
          key={item.id}
          need={needOf(item)}
          run={run}
          project={project}
          gate={{
            note,
            onNote,
            onDecide,
            answering,
            error,
            shortcuts: true,
            stopping,
            onStopping,
          }}
        />
      )}
      {!open && !INFORMS.has(item.notification_type) && (
        <p className="text-sm text-muted-foreground">Done: it left the inbox by itself.</p>
      )}
    </section>
  );
}

/** The step a run link opens at: the failed one of a failed run, the gate's of a question, else the latest. */
function stepOf(item: Notification, run: RunDetail | undefined): string | undefined {
  if (item.notification_type === "run_failed") return failedStep(run);
  const gate = gateOf(item);
  const at = gate ? gateStage(gate) : undefined;
  const steps = run?.steps ?? [];
  const gateStep = at
    ? steps.findLast((s) => s.stage_id === at.stage && s.attempt === at.attempt)
    : undefined;
  return (gateStep ?? steps.at(-1))?.id;
}

/**
 * The item's run and its PRs, under its title: the run (where it stands, opening at the step the item is about) and
 * each PR, on every item that has a run, asking or informing.
 */
function RunLinks({
  item,
  run,
  project,
}: {
  item: Notification;
  run: RunDetail | undefined;
  project: string;
}) {
  const step = stepOf(item, run);
  const prs = run?.prs ?? [];
  const repos = new Set(prs.map((pr) => pr.repo));
  const at = run && run.status !== "finished" ? stageOf(item, run) : undefined;
  return (
    <ul aria-label="Run and pull requests" className="flex flex-wrap items-center gap-2">
      <li className={cn(CARD, "px-2 py-1")}>
        <Link
          to="/projects/$project/runs/$runId"
          params={{ project, runId: item.run_id ?? "" }}
          search={step ? { step } : {}}
          className="inline-flex items-center gap-1.5 text-sm text-ink hover:underline"
        >
          {run ? <StatusDot status={runStatus(run)} /> : <Icon name="runs" />}
          Run
          {run && (
            <span className="text-ink-muted">
              · {runState(run).toLowerCase()}
              {at && ` at ${at.label}`}
            </span>
          )}
        </Link>
      </li>
      {prs.map((pr) => (
        <li key={pr.url} className={cn(CARD, "px-2 py-1")}>
          <PullRequestLink pr={pr} withRepo={repos.size > 1} />
        </li>
      ))}
    </ul>
  );
}

/**
 * The opened item (docs/spec/11-ui-and-notifications.md, Inbox): one framed card that fills the window's height and
 * scrolls inside itself. What it asks first, then the task it is about: the context to decide or answer. There is no
 * Resolve: an item asking for something leaves the inbox once that is done; one that informs, once read.
 */
export function ItemPane(props: PaneProps) {
  const { item, run, project } = props;
  const taskKey = item.task_key ?? run?.task_key ?? undefined;
  const [fillRef, height] = useFillHeight<HTMLElement>();
  return (
    <aside
      ref={fillRef}
      aria-label="Inbox item"
      style={{ height }}
      className={cn(CARD, "flex min-h-60 flex-col overflow-hidden")}
    >
      <TaskTextScopeContext value={scopeOf(project, taskKey)}>
        <div className="flex min-w-0 flex-col gap-6 overflow-y-auto px-4 py-3 wrap-anywhere">
          <Asked {...props} />
          {project && taskKey && <TaskContext project={project} taskKey={taskKey} />}
        </div>
      </TaskTextScopeContext>
    </aside>
  );
}
