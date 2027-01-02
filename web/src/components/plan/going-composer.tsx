import type { ReactNode } from "react";

import { LIMITS } from "@/api/limits";
import type { ChatSource } from "@/components/plan/chat-source";
import { Composer } from "@/components/plan/composer";
import { DiscardButton, PauseButton } from "@/components/plan/session-actions";
import type { SessionModel } from "@/components/plan/use-session";
import { ActionError } from "@/components/ui/action-error";
import type { ChatCommit } from "@/lib/chat-commit";

// The composer of a chat whose run goes, on the page of every chat (`ChatPage`); once it ended, `RestingComposer`.

/** The field's words between a chat's start and the agent's first reply. */
const EARLY = "Add anything it should know…";
const BEFORE_REPLY = "Nothing to discard before the first reply";
const WORKING = "The agent is working: pause once it answers";

/** What the field says, by where the session stands (docs/design/components-product.md, Composer). */
function placeholder({ starting, live }: SessionModel, commit: ChatCommit | undefined): string {
  if (starting) return EARLY;
  if (commit && live?.state === "committing")
    return commit.prAlone || commit.withPr
      ? "Ask for a change to this PR…"
      : "Ask for a follow-up…";
  const complete = commit && (commit.why === undefined || live?.commit_error != null);
  if (!complete) return "Message the agent…";
  return commit.prAlone ? "Ask for another change…" : "Ask for a change to the plan…";
}

/** What the composer says under its bar: why something was refused, or that the message queued was replaced. */
function said(session: SessionModel, refusal: Error | null): ReactNode {
  if (refusal) return <ActionError error={refusal} />;
  return (
    session.replaced && (
      <p role="status" className="text-xs text-muted-foreground">
        This message replaced the one queued: only the last one runs.
      </p>
    )
  );
}

/** The composer while the chat's run goes. */
export function GoingComposer({
  source,
  session,
  commit,
  main,
  mainOff,
  discards,
  end,
  refusal,
  onPaused,
}: {
  source: ChatSource;
  session: SessionModel;
  commit: ChatCommit | undefined;
  /** The chat's main action beside Send: its commit, or what sends its answer. */
  main: ReactNode;
  /** It is off, or there is none: Send is the main one. */
  mainOff: boolean;
  discards: boolean;
  /** End chat, when the chat may end. */
  end: ReactNode;
  refusal: Error | null;
  onPaused: () => void;
}) {
  const { live, waiting, stale, starting, pause } = session;
  const acting = live?.state === "committing";
  const actingWhy = `${commit?.words.running ?? "Working"}…`;
  return (
    <Composer
      commandsOf={source.offers ? source.project : undefined}
      value={session.composing}
      attached={session.attached}
      max={LIMITS.MessageIn.text}
      onChange={session.setComposing}
      onSend={session.onSend}
      asking={{
        questions: session.asked,
        sent: stale || live?.queued != null,
        refused: session.send.isError,
        onAnswer: session.onAnswer,
      }}
      acting={{ runId: session.runId, requests: session.requests, switches: true }}
      canSend={session.canSend}
      disabled={acting}
      sending={session.send.isPending}
      sendPrimary={mainOff}
      placeholder={placeholder(session, commit)}
      fieldRef={session.field}
      error={said(session, refusal)}
      discard={
        discards && (
          <DiscardButton
            discard={source.discard}
            disabled={acting || starting}
            why={acting ? actingWhy : BEFORE_REPLY}
          />
        )
      }
      end={end}
      pause={
        <PauseButton
          disabled={!waiting}
          why={acting ? actingWhy : WORKING}
          pending={pause.isPending}
          onPause={() => {
            pause.mutate(undefined, { onSuccess: onPaused });
          }}
        />
      }
      model={
        acting
          ? undefined
          : { choices: session.choices, picked: session.picked, onPick: session.setPicked }
      }
      after={main}
    />
  );
}
