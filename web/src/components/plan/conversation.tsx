import { Fragment, useMemo, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { Icon } from "@/components/icons";
import { AgentTurn } from "@/components/plan/agent-turn";
import { endedTurn } from "@/lib/ended-turn";
import { LiveTurn } from "@/components/plan/live-turn";
import { NoticeRow } from "@/components/output/notice-row";
import { Button } from "@/components/ui/button";
import { answerText, type QuestionAnswer } from "@/lib/chat-questions";
import {
  changedSince,
  checkpointChanges,
  diffStat,
  statLabel,
  type FileChange,
} from "@/lib/plan-changes";
import type { Notice } from "@/lib/transcript-notices";
import { cn } from "@/lib/utils";

// The planning view's conversation (docs/spec/ui-chats.md, Planning view): the task's messages as the
// runs recorded them, a note of what the planner edited where each checkpoint recorded it, the turn running streamed
// live (what it does folded into one line above its reply, which grows as it is written, in the place its recorded
// message then takes). What the agent
// asks is on the composer; the person's answers show here, each under its question. A command the agent ran by itself (`/compact`) is a notice row. It scrolls (on a narrow window with
// the pane it is in); the composer is docked under it.

type Message = Schemas["MessageOut"];
type Session = Schemas["SessionStatus"];
type Run = Schemas["RunDetail"];
type Queued = Schemas["QueuedMessage"];

const NO_ROWS: readonly TimedRow[] = [];
const NO_MESSAGES: readonly SentMessage[] = [];

type Item =
  | { at: string; message: Message }
  | { at: string; edited: FileChange[] }
  | { at: string; row: TimedRow };

/** A row of the conversation that is no message, at its time: an action's (Commit plan, Open PR). */
export interface TimedRow {
  at: string;
  key: string;
  node: ReactNode;
}

function Answers({ answers }: { answers: readonly Schemas["QuestionAnswer"][] }) {
  return (
    <dl className="flex flex-col gap-1 text-sm whitespace-pre-wrap">
      {answers.map((each, index) => (
        <div key={index}>
          <dt className="text-xs text-muted-foreground">{each.question}</dt>
          <dd>{answerText(each) || <span className="text-muted-foreground">Not answered</span>}</dd>
        </div>
      ))}
    </dl>
  );
}

/** A message sent, as the conversation shows it before it is recorded. */
export interface SentMessage {
  text: string;
  answers: readonly QuestionAnswer[];
  /** The API took it: the chat it starts records it once it is ready, so it shows as said. */
  taken?: boolean;
}

/**
 * A person's message. `note` marks one not taken yet (dashed, as a queued instruction is): sent and not answered by
 * the API, or queued behind the running turn, with its `action` (Cancel).
 */
export function PersonMessage({
  author,
  body,
  answers = [],
  note,
  action,
}: {
  author: string;
  body: string;
  /** To what the agent asked: shown each under its question, instead of `body`, which says them too. */
  answers?: readonly Schemas["QuestionAnswer"][] | undefined;
  note?: string | undefined;
  action?: ReactNode;
}) {
  return (
    <li
      aria-label={note && `${note}: ${body}`}
      className={cn(
        "flex max-w-[72ch] flex-col gap-1 self-end rounded-md border bg-sage-soft px-3 py-2",
        note && "border-dashed",
      )}
    >
      <span className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
        {author}
        {note && <span className="font-normal">· {note}</span>}
      </span>
      {answers.length > 0 ? (
        <Answers answers={answers} />
      ) : (
        <div className="text-sm whitespace-pre-wrap">{body}</div>
      )}
      {action && <div className="flex justify-end">{action}</div>}
    </li>
  );
}

/** The message queued behind the running turn: it runs as the next one, unless Cancel drops it. */
function QueuedMessage({
  queued,
  onCancel,
  cancelling,
}: {
  queued: Queued;
  onCancel: () => void;
  cancelling: boolean;
}) {
  return (
    <PersonMessage
      author={queued.author || "You"}
      body={queued.text}
      answers={queued.answers}
      note="Queued"
      action={
        <Button writes size="sm" variant="secondary" pending={cancelling} onClick={onCancel}>
          <Icon name="close" />
          Cancel
        </Button>
      }
    />
  );
}

/** A command the agent ran by itself (`/compact`), or one refused in a chat: a notice, never a failed turn. */
function commandNotice(text: string): Notice {
  return { noticeType: "compaction", severity: "info", text, nativeType: undefined };
}

/** A line of what happened (`fact`'s own message, what a checkpoint edited): mono 12 px, muted. */
function Note({ children }: { children: ReactNode }) {
  return <li className="py-1 font-mono text-xs text-muted-foreground">{children}</li>;
}

/** What a checkpoint edited. */
function EditedNote({ edited }: { edited: FileChange[] }) {
  return (
    <Note>
      ▸{" "}
      {edited.map((change, index) => (
        <span key={`${change.repo}:${change.path}`}>
          {index > 0 && " · "}
          <b className="font-bold text-ink">Edited</b> {change.path}{" "}
          <b className="font-bold text-ink">{statLabel(diffStat(change.diff))}</b>
        </span>
      ))}
    </Note>
  );
}

/** The conversation with a note wherever a checkpoint changed the spec, and its other rows, oldest first. */
function items(
  messages: readonly Message[],
  run: Run | undefined,
  rows: readonly TimedRow[],
): Item[] {
  const all: Item[] = messages.map((message) => ({ at: message.at, message }));
  for (const row of rows) all.push({ at: row.at, row });
  let before: FileChange[] = [];
  for (const checkpoint of checkpointChanges(run)) {
    const edited = changedSince(before, checkpoint.changes);
    if (edited.length > 0) all.push({ at: checkpoint.at, edited });
    before = checkpoint.changes;
  }
  return all.sort((a, b) => Date.parse(a.at) - Date.parse(b.at));
}

export function Conversation({
  project,
  run,
  session,
  messages,
  opening,
  lead,
  empty,
  pending = NO_MESSAGES,
  starting = false,
  onCancel,
  cancelling = false,
  rows = NO_ROWS,
  tail,
}: {
  project: string;
  run: Run | undefined;
  session: Session | undefined;
  messages: readonly Message[];
  /** A session task's first message, its body: the conversation starts with it. */
  opening?: string | undefined;
  /** What the chat is about, its first row whatever comes after: what a gate's run asks. */
  lead?: ReactNode;
  /** What an empty conversation says (a new session, before its first message). */
  empty?: ReactNode;
  /** The person's messages sent and not recorded yet: shown at once. */
  pending?: readonly SentMessage[] | undefined;
  /** The chat is being started: what is sent goes into its first turn, above it. */
  starting?: boolean;
  /** Cancel the message queued behind the running turn (`session.queued`). */
  onCancel?: () => void;
  cancelling?: boolean;
  /** Rows placed at their time among the messages: the session's action. */
  rows?: readonly TimedRow[];
  /** What ends the conversation: an AI edit's PR, a refused action. */
  tail?: ReactNode;
}) {
  const listed = useMemo(() => items(messages, run, rows), [messages, run, rows]);
  const waiting = session?.state === "waiting";
  const thinking = session?.state === "thinking";
  // a message sent shows its turn at once, before the API answers (not behind a turn running or an action)
  const turn = thinking || starting || (pending.length > 0 && (session === undefined || waiting));
  const sent = pending.map((each, index) => (
    <PersonMessage
      key={`sent:${String(index)}`}
      author="You"
      body={each.text}
      answers={each.answers}
      note={each.taken ? undefined : "Sending"}
    />
  ));
  const queues = thinking && !starting; // behind the turn running, not in it
  const last = messages.at(-1);
  return (
    <section
      aria-label="Conversation"
      className="flex min-h-0 flex-1 flex-col overflow-auto max-lg:flex-none max-lg:overflow-visible"
    >
      <ol className="flex flex-col gap-4 p-1 pb-4">
        {lead}
        {!opening && listed.length === 0 && pending.length === 0 && empty}
        {opening && <PersonMessage author="You" body={opening} />}
        {listed.map((item) =>
          "row" in item ? (
            <Fragment key={item.row.key}>{item.row.node}</Fragment>
          ) : "edited" in item ? (
            <EditedNote key={`edited:${item.at}`} edited={item.edited} />
          ) : item.message.author_type === "person" ? (
            <PersonMessage
              key={item.message.id}
              author={item.message.author}
              body={item.message.body}
              answers={item.message.answers}
            />
          ) : item.message.source === "command" ? (
            <li key={item.message.id}>
              <NoticeRow notice={commandNotice(item.message.body)} glyph={null} className="py-0" />
            </li>
          ) : item.message.author_type === "agent" || endedTurn(item.message) ? (
            <AgentTurn key={item.message.id} message={item.message} run={run} project={project} />
          ) : (
            <Note key={item.message.id}>{item.message.body}</Note>
          ),
        )}
        {!queues && sent}
        {turn && (
          <LiveTurn
            run={thinking ? run : undefined}
            stageId={session?.stage_id}
            since={last?.at}
            startedAt={
              (thinking || starting) && last?.author_type === "person" ? last.at : undefined
            }
            project={project}
            phase={thinking ? session.phase : undefined}
            starting={starting}
          />
        )}
        {session?.queued && (
          <QueuedMessage
            queued={session.queued}
            cancelling={cancelling}
            onCancel={() => onCancel?.()}
          />
        )}
        {queues && sent}
        {tail}
      </ol>
    </section>
  );
}
