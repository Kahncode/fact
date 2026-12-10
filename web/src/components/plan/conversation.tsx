import { useMemo, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { Markdown } from "@/components/markdown";
import { LiveTurn } from "@/components/plan/live-turn";
import { RelativeTime } from "@/components/relative-time";
import { Button } from "@/components/ui/button";
import { Tooltip } from "@/components/ui/tooltip";
import { useReadOnly } from "@/lib/access";
import {
  changedSince,
  checkpointChanges,
  diffStat,
  statLabel,
  type FileChange,
} from "@/lib/plan-changes";
import { questionIds } from "@/lib/proposal";
import { useSessionCopy } from "@/lib/session-variant";

// The planning view's conversation (docs/spec/11-ui-and-notifications.md, Planning view): the task's messages as the
// runs recorded them, a note of what the planner edited where each checkpoint recorded it, the turn running streamed
// live (its reply growing as it is written, in the place its recorded message then takes), and the planner's
// numbered questions as one-click answers. It scrolls; the composer is docked under it.

type Message = Schemas["MessageOut"];
type Session = Schemas["SessionStatus"];
type Run = Schemas["RunDetail"];

type Item = { at: string; message: Message } | { at: string; edited: FileChange[] };

export function PersonMessage({ author, body }: { author: string; body: string }) {
  return (
    <li className="flex max-w-[72ch] flex-col gap-1 self-end rounded-md border bg-sage-soft px-3 py-2">
      <span className="text-xs font-medium text-muted-foreground">{author}</span>
      <div className="text-sm whitespace-pre-wrap">{body}</div>
    </li>
  );
}

function AgentMessage({ message, project }: { message: Message; project: string }) {
  const copy = useSessionCopy();
  return (
    <li className="flex max-w-[72ch] flex-col gap-1">
      <span className="flex items-baseline gap-2 text-sm">
        <b className="font-medium">{copy.agent}</b>
        <span className="text-xs text-muted-foreground">
          <RelativeTime value={message.at} />
        </span>
      </span>
      <Markdown text={message.body} reading={false} project={project} />
    </li>
  );
}

/** A line of what happened (`fact`'s own message, what a checkpoint edited): mono 12 px, muted. */
function Note({ children }: { children: ReactNode }) {
  return <li className="py-1 font-mono text-xs text-muted-foreground">{children}</li>;
}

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

/** The planner's questions of its last reply, each answered with its recommendation in one click. */
function Choices({
  ids,
  onPick,
  onTakeAll,
  sending,
}: {
  ids: string[];
  onPick: (id: string) => void;
  onTakeAll: () => void;
  sending: boolean;
}) {
  const readOnly = useReadOnly(); // its buttons say so in their own tooltip
  return (
    <li aria-label="Answer the questions" role="group" className="flex flex-wrap gap-2">
      <Button writes size="sm" variant="secondary" pending={sending} onClick={onTakeAll}>
        Take every recommendation
      </Button>
      {ids.map((id) => (
        <Tooltip key={id} content={readOnly ? undefined : `Take the recommended answer to ${id}`}>
          <Button
            writes
            size="sm"
            variant="secondary"
            onClick={() => {
              onPick(id);
            }}
          >
            {id} yes
          </Button>
        </Tooltip>
      ))}
    </li>
  );
}

/** The conversation with a note wherever a checkpoint changed the spec, oldest first. */
function items(messages: readonly Message[], run: Run | undefined): Item[] {
  const all: Item[] = messages.map((message) => ({ at: message.at, message }));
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
  sending,
  onPick,
  onSend,
  empty,
}: {
  project: string;
  run: Run | undefined;
  session: Session | undefined;
  messages: readonly Message[];
  /** A session task's first message, its body: the conversation starts with it. */
  opening?: string | undefined;
  sending: boolean;
  /** A question's recommendation picked: it joins the composer. */
  onPick: (answer: string) => void;
  onSend: (text: string) => void;
  /** What an empty conversation says (a new session, before its first message). */
  empty?: ReactNode;
}) {
  const copy = useSessionCopy();
  const listed = useMemo(() => items(messages, run), [messages, run]);
  const waiting = session?.state === "waiting";
  const last = messages.at(-1);
  const ids = waiting && last?.author_type === "agent" ? questionIds(last.body) : [];
  return (
    <section aria-label="Conversation" className="flex min-h-0 flex-1 flex-col overflow-auto">
      <ol className="flex flex-col gap-4 p-1 pb-4">
        {!opening && listed.length === 0 && empty}
        {opening && <PersonMessage author="You" body={opening} />}
        {listed.map((item) =>
          "edited" in item ? (
            <EditedNote key={`edited:${item.at}`} edited={item.edited} />
          ) : item.message.author_type === "person" ? (
            <PersonMessage
              key={item.message.id}
              author={item.message.author}
              body={item.message.body}
            />
          ) : item.message.author_type === "agent" ? (
            <AgentMessage key={item.message.id} message={item.message} project={project} />
          ) : (
            <Note key={item.message.id}>{item.message.body}</Note>
          ),
        )}
        {session?.state === "thinking" && run && (
          <LiveTurn run={run} stageId={session.stage_id} since={last?.at} project={project} />
        )}
        {session?.state === "committing" && <Note>{copy.committing}…</Note>}
        {ids.length > 0 && (
          <Choices
            ids={ids}
            sending={sending}
            onPick={(id) => {
              onPick(`${id} yes`);
            }}
            onTakeAll={() => {
              onSend(`Yes to every recommendation (${ids.join(", ")}).`);
            }}
          />
        )}
      </ol>
    </section>
  );
}
