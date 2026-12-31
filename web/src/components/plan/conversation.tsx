import { Fragment, useMemo, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { AgentTurn } from "@/components/plan/agent-turn";
import { endedTurn } from "@/lib/ended-turn";
import { LiveTurn } from "@/components/plan/live-turn";
import type { PersonFile } from "@/components/plan/person-files";
import { PersonMessage, QueuedMessage } from "@/components/plan/person-message";
import { NoticeRow } from "@/components/output/notice-row";
import type { QuestionAnswer } from "@/lib/chat-questions";
import { chatFileAddress } from "@/lib/chat-files";
import {
  changedSince,
  checkpointChanges,
  diffStat,
  statLabel,
  type FileChange,
} from "@/lib/plan-changes";
import type { Notice } from "@/lib/transcript-notices";

// The planning view's conversation (docs/spec/ui-chats.md, Planning view): the task's messages as the
// runs recorded them, a note of what the agent edited where each checkpoint recorded it, the turn running streamed
// live (what it does folded into one line above its reply, which grows as it is written, in the place its recorded
// message then takes). What the agent asks is on the composer; the person's answers show here, each under its question. A
// command the agent ran by itself (`/compact`) is a notice row. What scrolls it, and follows its end, is the page's
// layout (`PlanLayout`), the composer docked under it.

type Message = Schemas["MessageOut"];
type Session = Schemas["SessionStatus"];
type Run = Schemas["RunDetail"];

const NO_ROWS: readonly TimedRow[] = [];
const NO_FILES: readonly PersonFile[] = [];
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

/** A chat's first message, kept as its task's body: `author` as `PersonMessage` takes it. */
export interface OpeningMessage {
  body: string;
  author: string | undefined;
  /** The run records it as its first message too, as one sent with files: it then shows once, as recorded. */
  recorded?: boolean;
}

/** A message sent, as the conversation shows it before it is recorded. */
export interface SentMessage {
  text: string;
  answers: readonly QuestionAnswer[];
  files: readonly PersonFile[];
  /** The API took it: the chat it starts records it once it is ready, so it shows as said. */
  taken?: boolean;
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

/**
 * What opens the conversation: the task's body, unless the first message says it again, as one sent with files does. A
 * message of files alone leaves the body blank.
 */
function openingOf(
  opening: OpeningMessage | undefined,
  messages: readonly Message[],
  pending: readonly SentMessage[],
): OpeningMessage | undefined {
  const text = opening?.body.trim();
  if (!text) return undefined;
  const twice = opening?.recorded === true;
  const [recorded] = messages;
  const again = recorded
    ? recorded.author_type === "person" &&
      (twice || recorded.files.length > 0) &&
      recorded.body.trim() === text
    : pending[0] && pending[0].files.length > 0 && pending[0].text.trim() === text;
  return again ? undefined : opening;
}

export function Conversation({
  project,
  run,
  session,
  messages,
  opening: body,
  lead,
  empty,
  pending = NO_MESSAGES,
  sentFiles = NO_FILES,
  starting = false,
  paused,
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
  opening?: OpeningMessage | undefined;
  /** What the chat is about, its first row whatever comes after: what a gate's run asks. */
  lead?: ReactNode;
  /** What an empty conversation says (a new session, before its first message). */
  empty?: ReactNode;
  /** The person's messages sent and not recorded yet: shown at once. */
  pending?: readonly SentMessage[] | undefined;
  /** The files last sent from this page, drawn while their message is queued. */
  sentFiles?: readonly PersonFile[];
  /** The chat is being started: what is sent goes into its first turn, above it. */
  starting?: boolean;
  /** What paused the chat: its live turn says it, else a line of its own at the end. */
  paused?: Schemas["RunPause"] | null | undefined;
  /** Cancel the message queued behind the running turn (`session.queued`). */
  onCancel?: () => void;
  cancelling?: boolean;
  /** Rows placed at their time among the messages: the session's action. */
  rows?: readonly TimedRow[];
  /** What ends the conversation: an AI edit's PR, a refused action. */
  tail?: ReactNode;
}) {
  const listed = useMemo(() => items(messages, run, rows), [messages, run, rows]);
  const opening = openingOf(body, messages, pending);
  const waiting = session?.state === "waiting";
  const thinking = session?.state === "thinking";
  // a message sent shows its turn at once, before the API answers (not behind a turn running or an action)
  const turn = thinking || starting || (pending.length > 0 && (session === undefined || waiting));
  const sent = pending.map((each, index) => (
    <PersonMessage
      key={`sent:${String(index)}`}
      author={undefined}
      body={each.text}
      answers={each.answers}
      files={each.files}
      note={each.taken ? undefined : "Sending"}
    />
  ));
  const queues = thinking && !starting; // behind the turn running, not in it
  const last = messages.at(-1);
  return (
    <section aria-label="Conversation">
      <ol className="flex flex-col gap-4 p-1 pb-4">
        {lead}
        {!opening && listed.length === 0 && pending.length === 0 && empty}
        {opening && <PersonMessage author={opening.author} body={opening.body} />}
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
              files={item.message.files}
              addressOf={(file) => chatFileAddress(item.message, file)}
              deleted={item.message.files_deleted}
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
            paused={paused ?? undefined}
          />
        )}
        {session?.queued && (
          <QueuedMessage
            queued={session.queued}
            files={session.queued.files?.map(
              (file) => sentFiles.find((sent) => sent.id === file.id) ?? file,
            )}
            cancelling={cancelling}
            onCancel={() => onCancel?.()}
          />
        )}
        {queues && sent}
        {tail}
        {paused && !turn && (
          <LiveTurn run={undefined} stageId={undefined} project={project} paused={paused} />
        )}
      </ol>
    </section>
  );
}
