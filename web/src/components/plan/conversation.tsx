import { useMemo, type ReactNode, type RefObject } from "react";

import type { Schemas } from "@/api/client";
import { Icon } from "@/components/icons";
import { Markdown } from "@/components/markdown";
import { LiveTurn } from "@/components/plan/live-turn";
import { RelativeTime } from "@/components/relative-time";
import { Writes } from "@/components/read-only";
import { Button } from "@/components/ui/button";
import { Textarea } from "@/components/ui/textarea";
import { Tooltip } from "@/components/ui/tooltip";
import { useReadOnly } from "@/lib/access";
import { landings, type Landing } from "@/lib/landings";
import { questionIds } from "@/lib/proposal";
import { Surface } from "@/components/ui/surface";

// The planning view's left column (docs/spec/11-ui-and-notifications.md, Planning view): the task's conversation, its
// messages as the run recorded them, each push the session made noted where it happened, the turn running streamed
// live, the planner's numbered questions as one-click answers, and the composer at the bottom.

type Message = Schemas["MessageOut"];
type Session = Schemas["SessionStatus"];
type Run = Schemas["RunDetail"];

type Item = { at: string; message: Message } | { at: string; landing: Landing };

function PersonMessage({ author, body }: { author: string; body: string }) {
  return (
    <li className="flex flex-col items-end gap-1">
      <span className="text-xs text-muted-foreground">{author}</span>
      <div className="max-w-[85%] rounded-md bg-paper-sunken px-3 py-2 text-sm whitespace-pre-wrap">
        {body}
      </div>
    </li>
  );
}

function AgentMessage({ message, project }: { message: Message; project: string }) {
  return (
    <li className="flex flex-col gap-1">
      <span className="inline-flex items-center gap-1 text-xs text-muted-foreground">
        <Icon name="agent" />
        {message.author} · <RelativeTime value={message.at} />
      </span>
      <Surface padding="compact">
        <Markdown text={message.body} reading={false} project={project} />
      </Surface>
    </li>
  );
}

function Note({ children }: { children: ReactNode }) {
  return <li className="px-1 text-xs text-muted-foreground">{children}</li>;
}

function PushNote({ landing }: { landing: Landing }) {
  const count = landing.commits.length;
  return (
    <Note>
      <Icon name="pr" /> Pushed {count} commit{count === 1 ? "" : "s"} to{" "}
      <a
        href={`https://github.com/${landing.repo}/commit/${landing.head}`}
        target="_blank"
        rel="noreferrer"
        className="text-sage-ink hover:underline"
      >
        {landing.repo}@{landing.head.slice(0, 7)}
      </a>
      {landing.commits[0] && `: ${landing.commits.map((c) => c.subject).join(", ")}`}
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
      <Button writes size="sm" pending={sending} onClick={onTakeAll}>
        <Icon name="approve" />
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

export function Conversation({
  project,
  run,
  session,
  messages,
  opening,
  composing,
  onComposingChange,
  composerRef,
  onSend,
  sending,
  sendError,
}: {
  project: string;
  run: Run | undefined;
  session: Session | undefined;
  messages: readonly Message[];
  /** A session task's first message, its body: the conversation starts with it. */
  opening: string | undefined;
  composing: string;
  onComposingChange: (text: string) => void;
  composerRef: RefObject<HTMLTextAreaElement | null>;
  onSend: (text: string) => void;
  sending: boolean;
  sendError: Error | null;
}) {
  const items = useMemo(() => {
    const all: Item[] = [
      ...messages.map((message) => ({ at: message.at, message })),
      ...landings(run).map((landing) => ({ at: landing.at, landing })),
    ];
    return all.sort((a, b) => Date.parse(a.at) - Date.parse(b.at));
  }, [messages, run]);
  const waiting = session?.state === "waiting";
  const last = messages.at(-1);
  const ids = waiting && last?.author_type === "agent" ? questionIds(last.body) : [];
  const send = () => {
    if (composing.trim()) onSend(composing);
  };
  return (
    <section aria-label="Conversation" className="flex min-h-0 flex-col gap-3">
      <ol className="flex flex-col gap-3">
        {opening && <PersonMessage author="You" body={opening} />}
        {items.map((item) =>
          "landing" in item ? (
            <PushNote key={`${item.landing.repo}:${item.landing.head}`} landing={item.landing} />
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
        {session?.state === "thinking" && run && <LiveTurn run={run} stageId={session.stage_id} />}
        {session?.state === "applying" && <Note>Applying the proposal…</Note>}
        {ids.length > 0 && (
          <Choices
            ids={ids}
            sending={sending}
            onPick={(id) => {
              onComposingChange(
                composing.trim() ? `${composing.trimEnd()}\n${id} yes` : `${id} yes`,
              );
            }}
            onTakeAll={() => {
              onSend(`Yes to every recommendation (${ids.join(", ")}).`);
            }}
          />
        )}
      </ol>
      <form
        aria-label="Message the planner"
        className="sticky bottom-0 flex flex-col gap-2 border-t bg-background pt-3"
        onSubmit={(event) => {
          event.preventDefault();
          send();
        }}
      >
        <Writes className="flex w-full flex-col">
          {(readOnly) => (
            <Textarea
              ref={composerRef}
              aria-label="Message"
              rows={3}
              value={composing}
              disabled={readOnly}
              placeholder={waiting ? "Answer, or ask for changes" : "The planner is busy…"}
              onChange={(event) => {
                onComposingChange(event.target.value);
              }}
              onKeyDown={(event) => {
                if (event.key === "Enter" && (event.metaKey || event.ctrlKey)) {
                  event.preventDefault();
                  if (waiting) send();
                }
              }}
            />
          )}
        </Writes>
        <div className="flex items-center justify-between gap-2">
          <span className="text-xs text-muted-foreground">Ctrl+Enter sends</span>
          <Button
            writes
            type="submit"
            size="sm"
            disabled={!waiting || !composing.trim()}
            pending={sending}
          >
            <Icon name="instruct" />
            Send
          </Button>
        </div>
        {sendError && (
          <p role="alert" className="text-sm text-status-failed">
            Could not send the message: {sendError.message}
          </p>
        )}
      </form>
    </section>
  );
}
