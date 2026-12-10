import { Link } from "@tanstack/react-router";

import type { Decision } from "@/components/needs-you/gate";
import {
  gateOf,
  gateStage,
  INFORMS,
  NOTIFICATION_TYPE_LABELS,
  messageOf,
  type Notification,
  type RunDetail,
} from "@/components/inbox/model";
import { failedStep, needOf } from "@/components/needs-you/need";
import { NeedsYou } from "@/components/needs-you/needs-you";
import { FiledDrop } from "@/components/inbox/filed-drop";
import { NotificationTypeIcon } from "@/components/inbox/notification-type-icon";
import { TaskContext } from "@/components/inbox/task-context";
import { LinkifiedText } from "@/components/linkified-text";
import { RelativeTime } from "@/components/relative-time";
import { Heading } from "@/components/ui/heading";
import { CARD } from "@/components/ui/surface";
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

/** The notification types whose message the Needs you card shows. */
const SHOWN_BY_CARD = new Set(["gate_waiting", "prs_ready", "task_held"]);

/**
 * What is asked: its notification type, stage, attempt and age, the question or message, and the reply or the
 * notification type's action (a filed idea's Drop, `FiledDrop`).
 */
function Asked(props: PaneProps) {
  const { item, run, project, note, onNote, onDecide, answering, error } = props;
  const open = item.resolved_at === null;
  const asks = open && !INFORMS.has(item.notification_type);
  const at = stageOf(item, run);
  // the card shows a gate's question, a review's reasons and a hold's why itself
  const message = SHOWN_BY_CARD.has(item.notification_type) ? "" : messageOf(item);
  return (
    <section aria-label="What is asked" className="flex min-w-0 flex-col gap-3">
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
        <span className="inline-flex items-center gap-1.5 font-medium text-ink">
          <NotificationTypeIcon notificationType={item.notification_type} className="size-5" />
          {NOTIFICATION_TYPE_LABELS[item.notification_type] ?? item.notification_type}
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
      {message && (
        <p className="reading text-sm wrap-anywhere whitespace-pre-wrap">
          <LinkifiedText text={message} />
        </p>
      )}
      {asks && (
        <NeedsYou
          key={item.id}
          need={needOf(item)}
          run={run}
          project={project}
          gate={{ note, onNote, onDecide, answering, error, shortcuts: true }}
        />
      )}
      {!open && !INFORMS.has(item.notification_type) && (
        <p className="text-sm text-muted-foreground">Done: it left the inbox by itself.</p>
      )}
      {item.notification_type === "task_filed" && project && item.task_key && (
        <FiledDrop project={project} taskKey={item.task_key} />
      )}
      {!asks && item.run_id && project && <OpenRun item={item} run={run} project={project} />}
    </section>
  );
}

/** The link to the item's run: to the step it failed at, for a failed run. */
function OpenRun({
  item,
  run,
  project,
}: {
  item: Notification;
  run: RunDetail | undefined;
  project: string;
}) {
  const step = item.notification_type === "run_failed" ? failedStep(run) : undefined;
  return (
    <Link
      to="/projects/$project/runs/$runId"
      params={{ project, runId: item.run_id ?? "" }}
      search={step ? { step } : {}}
      className="self-start text-sm text-sage-ink hover:underline"
    >
      {step ? "Open the failed step" : "Open the run"}
    </Link>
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
