import type { ReactNode } from "react";

import { useTask } from "@/api/task-queries";
import type { Decision, GateControls } from "@/components/needs-you/gate-fields";
import { ItemLinks } from "@/components/inbox/item-links";
import { stageAbout } from "@/components/inbox/item-stage";
import {
  lookOf,
  type Notification,
  type NotificationType,
  type RunDetail,
} from "@/components/inbox/model";
import { MESSAGE_IN_CARD, needOf } from "@/components/needs-you/need";
import { NeedsYou } from "@/components/needs-you/needs-you";
import { FiledCard } from "@/components/inbox/filed-card";
import { NoticeMessage } from "@/components/inbox/notice-message";
import { NotificationTypeIcon } from "@/components/inbox/notification-type-icon";
import { TaskContext } from "@/components/inbox/task-context";
import { TaskFolds } from "@/components/inbox/task-folds";
import { LinkifiedText } from "@/components/linkified-text";
import { RelativeTime } from "@/components/relative-time";
import { Heading } from "@/components/ui/heading";
import { Callout } from "@/components/ui/callout";
import { CARD } from "@/components/ui/surface";
import type { InboxControls } from "@/lib/inbox-search";
import { useNarrow, useNarrowFrame } from "@/lib/narrow";
import { scopeOf, TaskTextScopeContext } from "@/lib/task-text-scope";
import { useFillHeight } from "@/lib/use-fill-height";
import { cn } from "@/lib/utils";

export interface PaneProps {
  item: Notification;
  run: RunDetail | undefined;
  project: string | undefined;
  note: string;
  onNote: (note: string) => void;
  onDecide: GateControls["onDecide"];
  answering: Decision | undefined;
  /** The confirmation the answer asks for (`GateControls.confirm`). */
  confirm?: ReactNode;
  error: Error | null;
  /** Whether the gate's Stop form is open (`x`), and its setter. */
  stopping: boolean;
  onStopping: (open: boolean) => void;
}

/** The notification types whose message the Needs you card writes its own way. */
const SHOWN_BY_CARD: ReadonlySet<string> = new Set<NotificationType>([
  "gate_waiting",
  "prs_ready",
  "deployment_approval",
  "task_held",
  "chat_open",
]);

/** The task the item is about: its own, else its run's. */
function keyOf({ item, run }: Pick<PaneProps, "item" | "run">): string | undefined {
  return item.task_key ?? run?.task_key ?? undefined;
}

/** The task's title, its key until it is known (or when it has none). */
function TaskTitle({ project, taskKey }: { project: string; taskKey: string }) {
  const title = useTask(project, taskKey).data?.title;
  return [title, taskKey].find(Boolean);
}

/** The item's message as sent, under its own title where the pane's heading is not it. */
function Message({ title, body }: { title: string; body: string }) {
  if (!title && !body) return null;
  return (
    <Callout icon={null}>
      {title && (
        <p className="reading font-medium">
          <LinkifiedText text={title} />
        </p>
      )}
      {body && (
        <p className="reading whitespace-pre-wrap">
          <LinkifiedText text={body} />
        </p>
      )}
    </Callout>
  );
}

/**
 * What is asked: its notification type, stage, attempt and age, the question or message, and the reply or the
 * notification type's actions (a filed idea's or planned task's Plan and Drop, `FiledCard`).
 */
function Asked(props: PaneProps) {
  const { item, run, project, note, onNote, onDecide, answering, error, confirm } = props;
  const { stopping, onStopping } = props;
  const narrow = useNarrow();
  const taskKey = keyOf(props);
  const open = item.resolved_at === null;
  const asks = open && !item.informs;
  const at = stageAbout(item, run);
  const filed = item.notification_type === "task_filed";
  const notice = item.notification_type === "step_notice";
  // the card shows a gate's question, a review's reasons and a hold's why itself, and a problem's message as sent
  const inCard =
    filed ||
    notice ||
    SHOWN_BY_CARD.has(item.notification_type) ||
    (asks && project !== undefined && MESSAGE_IN_CARD.has(item.notification_type));
  // on a narrow window the heading is the task's title: the message then says the item's own
  const taskTitled = narrow && project !== undefined && taskKey !== undefined;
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
      {narrow ? (
        <Heading level="page" className="wrap-anywhere">
          {taskTitled ? (
            <TaskTitle project={project} taskKey={taskKey} />
          ) : (
            <LinkifiedText text={item.title} />
          )}
        </Heading>
      ) : (
        <Heading level="section" className="reading wrap-anywhere">
          <LinkifiedText text={item.title} />
        </Heading>
      )}
      {project && (
        <ItemLinks item={item} run={run} project={project} taskKey={narrow ? taskKey : undefined} />
      )}
      {filed && <FiledCard item={item} project={project} />}
      {notice && (
        <NoticeMessage item={item} project={project} title={taskTitled ? item.title : ""} />
      )}
      {!inCard && <Message title={taskTitled ? item.title : ""} body={item.body.trim()} />}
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
            confirm,
            shortcuts: true,
            stopping,
            onStopping,
          }}
        />
      )}
      {!open && !item.informs && (
        <p className="text-sm text-muted-foreground">Done: this item left the inbox by itself.</p>
      )}
    </section>
  );
}

/**
 * The opened item's own page on a narrow window (docs/spec/ui-inbox.md, On a narrow window), in the list's place: Back
 * returns to the list of `scope`'s Inbox, or of Home's.
 */
export function ItemPage({
  scope,
  controls,
  children,
}: {
  scope: string | undefined;
  /** What the list shows, which stays in the address when Back leads to it. */
  controls: InboxControls;
  children: ReactNode;
}) {
  const search = { ...controls };
  useNarrowFrame({
    back: scope
      ? {
          label: "Inbox",
          to: "/projects/$project/inbox",
          params: { project: scope },
          search,
          inPlace: true,
        }
      : { label: "Inbox", to: "/inbox", search, inPlace: true },
    line: scope ?? "Home",
  });
  return children;
}

/** One framed card that fills the window's height and scrolls inside itself. */
function FramedPane({ children }: { children: ReactNode }) {
  const [fillRef, height] = useFillHeight<HTMLElement>();
  return (
    <aside
      ref={fillRef}
      aria-label="Inbox item"
      style={{ height }}
      className={cn(CARD, "flex min-h-60 flex-col overflow-hidden")}
    >
      <div className="flex min-w-0 flex-col gap-6 overflow-y-auto px-4 py-3 wrap-anywhere">
        {children}
      </div>
    </aside>
  );
}

/**
 * The opened item (docs/spec/ui-inbox.md, Inbox): what it asks first, then the task it is about, the context to decide
 * or answer; in a framed card beside the list, or on a page of its own on a narrow window (`ItemPage`). There is no
 * Resolve: an item asking for something leaves the inbox once that is done; one that informs, once read.
 */
export function ItemPane(props: PaneProps) {
  const { project } = props;
  const narrow = useNarrow();
  const taskKey = keyOf(props);
  const asked = <Asked {...props} />;
  return (
    <TaskTextScopeContext value={scopeOf(project, taskKey)}>
      {narrow ? (
        <section aria-label="Inbox item" className="flex min-w-0 flex-col gap-4 wrap-anywhere">
          {asked}
          {project && taskKey && <TaskFolds project={project} taskKey={taskKey} />}
        </section>
      ) : (
        <FramedPane>
          {asked}
          {project && taskKey && <TaskContext project={project} taskKey={taskKey} />}
        </FramedPane>
      )}
    </TaskTextScopeContext>
  );
}
