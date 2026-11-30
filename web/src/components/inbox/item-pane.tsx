import { Link } from "@tanstack/react-router";

import type { Decision } from "@/components/inbox/actions";
import {
  gateOf,
  gateStage,
  KIND_DOT,
  KIND_LABELS,
  messageOf,
  reviewReasons,
  type Notification,
  type RunDetail,
} from "@/components/inbox/model";
import { NeedsYou } from "@/components/inbox/needs-you";
import { TaskContext } from "@/components/inbox/task-context";
import { LinkifiedText } from "@/components/linkified-text";
import { RelativeTime } from "@/components/relative-time";
import { Button } from "@/components/ui/button";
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
  answering: boolean;
  error: string | undefined;
}

/** A gate's call to action: a reply to its question (above), then Approve or Reject. */
function Gate({ note, onNote, onDecide, answering }: PaneProps) {
  return (
    <form
      aria-label="Needs you"
      className="flex flex-col gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        onDecide("approve");
      }}
    >
      <label className="flex flex-col gap-1 text-sm font-medium">
        Reply
        <textarea
          value={note}
          onChange={(event) => {
            onNote(event.target.value);
          }}
          rows={3}
          placeholder="For the run, such as why you reject"
          className="rounded-md border bg-paper px-3 py-2 text-sm font-normal focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
        />
      </label>
      <div className="flex flex-wrap gap-2">
        <Button type="submit" size="sm" disabled={answering}>
          Approve <kbd className="text-xs opacity-70">a</kbd>
        </Button>
        <Button
          type="button"
          size="sm"
          variant="outline"
          disabled={answering}
          onClick={() => {
            onDecide("reject");
          }}
        >
          Reject <kbd className="text-xs opacity-70">x</kbd>
        </Button>
      </div>
    </form>
  );
}

function Reasons({ item }: { item: Notification }) {
  const reasons = reviewReasons(item.body);
  if (reasons.length === 0) return null;
  return (
    <div className="flex flex-col gap-1 text-sm">
      <h3 className="font-sans font-medium">Why a review</h3>
      <ul aria-label="Why a review" className="list-disc pl-5">
        {reasons.map((why) => (
          <li key={why}>
            <LinkifiedText text={why} />
          </li>
        ))}
      </ul>
    </div>
  );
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

/** The kinds whose call to action already opens the run. */
const CTA_OPENS_RUN = new Set(["prs_ready", "run_failed", "task_held", "usage_wait"]);
/** The kinds that only inform: read, they leave the inbox (`fact.core.enums.INFORMATIONAL_KINDS`). */
const INFORMS = new Set(["run_finished", "step_notice"]);

/** What is asked: its kind, stage, attempt and age, the question or message, and the reply or the kind's action. */
function Asked(props: PaneProps) {
  const { item, run, project, error } = props;
  const gate = gateOf(item);
  const open = item.resolved_at === null;
  const at = stageOf(item, run);
  // a review's reasons and a hold's are in their own parts below
  const message = item.kind === "prs_ready" || item.kind === "task_held" ? "" : messageOf(item);
  return (
    <section aria-label="What is asked" className="flex min-w-0 flex-col gap-3">
      <p className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-muted-foreground">
        <span className="inline-flex items-center gap-1.5 font-medium text-ink">
          <span
            aria-hidden="true"
            className={cn("size-2 rounded-full", KIND_DOT[item.kind] ?? "bg-status-queued")}
          />
          {KIND_LABELS[item.kind] ?? item.kind}
        </span>
        {at && <span>· {at.label}</span>}
        {at && <span>· attempt {at.attempt}</span>}
        <span>
          · <RelativeTime value={item.created_at} />
        </span>
      </p>
      <h2 className="reading text-lg leading-snug wrap-anywhere">
        <LinkifiedText text={item.title} />
      </h2>
      {message && (
        <p className="reading text-sm wrap-anywhere whitespace-pre-wrap">
          <LinkifiedText text={message} />
        </p>
      )}
      {item.kind === "prs_ready" && <Reasons item={item} />}
      {open && gate && <Gate {...props} />}
      {open && !gate && <NeedsYou item={item} run={run} project={project} />}
      {!open && !INFORMS.has(item.kind) && (
        <p className="text-sm text-muted-foreground">Done: it left the inbox by itself.</p>
      )}
      {error && (
        <p role="alert" className="text-sm text-status-failed">
          {error}
        </p>
      )}
      {!(open && CTA_OPENS_RUN.has(item.kind)) && item.run_id && project && (
        <Link
          to="/$project/runs/$runId"
          params={{ project, runId: item.run_id }}
          className="self-start text-sm text-sage-ink hover:underline"
        >
          Open the run
        </Link>
      )}
    </section>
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
      aria-label="Notification"
      style={{ height }}
      className="flex min-h-60 flex-col overflow-hidden rounded-lg border bg-card shadow-sm"
    >
      <TaskTextScopeContext value={scopeOf(project, taskKey)}>
        <div className="flex min-w-0 flex-col gap-6 overflow-y-auto p-5 wrap-anywhere">
          <Asked {...props} />
          {project && taskKey && <TaskContext project={project} taskKey={taskKey} />}
        </div>
      </TaskTextScopeContext>
    </aside>
  );
}
