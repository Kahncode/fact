import type { ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { Icon } from "@/components/icons";
import { PersonFiles, type PersonFile } from "@/components/plan/person-files";
import { Button } from "@/components/ui/button";
import { answerText } from "@/lib/chat-questions";
import type { ChatFile } from "@/lib/chat-files";
import { useOwnAuthor } from "@/lib/own-author";
import { cn } from "@/lib/utils";

// A person's message in a conversation (docs/spec/ui-chats.md, Planning view): recorded, being sent, or queued behind
// the running turn.

type Queued = Schemas["QueuedMessage"];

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

/**
 * A person's message. `note` marks one not taken yet (dashed, as a queued instruction is): sent and not answered by
 * the API, or queued behind the running turn, with its `action` (Cancel). Its heading is "You" for the person reading
 * and the author's username otherwise, decided here for every view of a conversation.
 */
export function PersonMessage({
  author,
  body,
  answers = [],
  files = [],
  addressOf,
  deleted = false,
  note,
  action,
}: {
  /** Who wrote it, as the API signs it; undefined for the person's own, not recorded yet. */
  author: string | undefined;
  body: string;
  /** To what the agent asked: shown each under its question, instead of `body`, which says them too. */
  answers?: readonly Schemas["QuestionAnswer"][] | undefined;
  /** What they attached, `addressOf` each once it is recorded, `deleted` with its run's files. */
  files?: readonly PersonFile[] | undefined;
  addressOf?: (file: ChatFile) => string;
  deleted?: boolean;
  note?: string | undefined;
  action?: ReactNode;
}) {
  const own = useOwnAuthor();
  return (
    <li
      aria-label={note && `${note}: ${body || files.map((file) => file.name).join(", ")}`}
      className={cn(
        "flex max-w-[72ch] flex-col gap-1 self-end rounded-md border bg-sage-soft px-3 py-2",
        note && "border-dashed",
      )}
    >
      <span className="flex items-center gap-2 text-xs font-medium text-muted-foreground">
        {author === undefined || author === own ? "You" : author}
        {note && <span className="font-normal">· {note}</span>}
      </span>
      {answers.length > 0 ? (
        <Answers answers={answers} />
      ) : (
        body && <div className="text-sm whitespace-pre-wrap">{body}</div>
      )}
      {files.length > 0 && <PersonFiles files={files} addressOf={addressOf} deleted={deleted} />}
      {action && <div className="flex justify-end">{action}</div>}
    </li>
  );
}

/** The message queued behind the running turn: it runs as the next one, unless Cancel drops it. */
export function QueuedMessage({
  queued,
  files,
  onCancel,
  cancelling,
}: {
  queued: Queued;
  files: readonly PersonFile[] | undefined;
  onCancel: () => void;
  cancelling: boolean;
}) {
  return (
    <PersonMessage
      author={queued.author}
      body={queued.text}
      answers={queued.answers}
      files={files}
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
