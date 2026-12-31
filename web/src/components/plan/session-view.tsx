import { useEffect, useMemo, type ReactNode } from "react";

import { LIMITS } from "@/api/limits";
import { Composer } from "@/components/plan/composer";
import { Conversation, type OpeningMessage, type TimedRow } from "@/components/plan/conversation";
import { PlanHeader } from "@/components/plan/plan-header";
import { PlanLayout } from "@/components/plan/plan-panel";
import { DiscardButton, PauseButton } from "@/components/plan/session-actions";
import type { SessionModel } from "@/components/plan/use-session";
import { useActionRows, type ActionOptions } from "@/components/plan/use-action-rows";
import { ActionError } from "@/components/ui/action-error";
import type { ChatWord } from "@/lib/chat-state";
import { withoutActionMessages } from "@/lib/session-action";
import { useSessionCopy } from "@/lib/session-variant";

// The session page (docs/spec/ui-chats.md, Planning view; AI edit): a full-page conversation beside a
// live side panel, every action docked beside Send (Discard, Pause, Send, then the commit), each with its icon, and the
// header holding none. Planning, AI edit, a gate's chat and a chat on results are its variants (`SessionVariantContext`): each gives its panel, its
// commit and its words, the rest is this. Once the run ended, the variant's next actions take the composer's place.

/** The field's words between a chat's start and the agent's first reply. */
const EARLY = "Add anything it should know…";
const NO_ROWS: readonly TimedRow[] = [];

export interface Frame {
  project: string;
  title: string;
  /** Where the page is (`TaskCrumbs` on planning's). */
  crumbs: ReactNode;
  /** The side panel: planning's Spec and Tasks, AI edit's `.fact/` changes. */
  panel: ReactNode;
  /** What the panel holds, and its name when the variant's does not fit: on a narrow window, the switch beside Chat. */
  panelCount?: number | undefined;
  panelName?: string | undefined;
  /** The commit beside Send: Commit plan, Open PR. */
  commit: ReactNode;
}

/** A session that has a run: its conversation and, while the run goes, the composer, else `ended`. */
export function SessionView({
  project,
  title,
  crumbs,
  panel,
  panelCount,
  panelName,
  commit,
  model,
  opening,
  lead,
  placeholder,
  sendPrimary,
  discardKey,
  discard = true,
  ended,
  endedWord,
  empty,
  onPaused,
  actions = {},
  rows: more = NO_ROWS,
  tail,
}: Frame & {
  model: SessionModel;
  /** A session task's first message, its body: the conversation starts with it. */
  opening?: OpeningMessage | undefined;
  /** The conversation's first row (`Conversation`). */
  lead?: ReactNode;
  placeholder: string;
  /** Send is the bar's main action, until the session may commit. */
  sendPrimary: boolean;
  /** The task whose draft Discard deletes (on AI edit's page, the project's edit is); "": none (a gate's chat). */
  discardKey: string;
  /** Whether the session keeps a draft Discard deletes: a gate's chat has none, and ends with its gate. */
  discard?: boolean;
  ended: ReactNode;
  /** How the chat ended, when the run alone does not say it (an AI edit's PR). */
  endedWord?: ChatWord | undefined;
  /** What a conversation without a message says. */
  empty?: ReactNode;
  onPaused?: () => void;
  actions?: ActionOptions;
  /** Rows of the variant's own, at their time: the ending taken in a chat on results. */
  rows?: readonly TimedRow[];
  /** What ends the conversation: an AI edit's PR. */
  tail?: ReactNode;
}) {
  const copy = useSessionCopy();
  const { live, waiting, starting, field, pause, actionError: refusal } = model;
  // a chat just started is ready for what the person wants to add
  useEffect(() => {
    if (starting) field.current?.focus();
  }, [starting, field]);
  const { action, rows, refused } = useActionRows(model, actions);
  const messages = useMemo(
    () => withoutActionMessages(model.messages, model.run, action, copy.commit),
    [model.messages, model.run, action, copy.commit],
  );
  const acting = live?.state === "committing";
  const before = "Nothing to discard before the first reply";
  const working = `The ${copy.agent.toLowerCase()} is working: pause once it answers`;
  return (
    <PlanLayout
      header={
        <PlanHeader
          project={project}
          title={title}
          crumbs={crumbs}
          run={model.run}
          session={live}
          started={model.runId !== ""}
          state={model.state}
          ended={model.going ? undefined : endedWord}
        />
      }
      conversation={
        <Conversation
          project={project}
          run={model.run}
          session={live}
          messages={messages}
          opening={opening}
          lead={lead}
          pending={model.pending}
          sentFiles={model.attached.sent}
          starting={starting}
          paused={model.state === "paused" ? model.run?.paused : undefined}
          cancelling={model.cancel.isPending}
          onCancel={model.onCancel}
          empty={empty && <li className="max-w-[72ch] text-sm text-muted-foreground">{empty}</li>}
          rows={[...rows, ...more]}
          tail={
            <>
              {refused}
              {tail}
            </>
          }
        />
      }
      composer={
        model.going ? (
          <Composer
            project={project}
            value={model.composing}
            attached={model.attached}
            max={LIMITS.MessageIn.text}
            onChange={model.setComposing}
            onSend={model.onSend}
            asking={{
              questions: model.asked,
              sent: model.stale || live?.queued != null,
              refused: model.send.isError,
              onAnswer: model.onAnswer,
            }}
            canSend={model.canSend}
            disabled={acting}
            sending={model.send.isPending}
            sendPrimary={sendPrimary}
            placeholder={starting ? EARLY : placeholder}
            fieldRef={model.field}
            error={
              refusal ? (
                <ActionError error={refusal} />
              ) : (
                model.replaced && (
                  <p role="status" className="text-xs text-muted-foreground">
                    This message replaced the one queued: only the last one runs.
                  </p>
                )
              )
            }
            discard={
              discard && (
                <DiscardButton
                  project={project}
                  taskKey={discardKey}
                  disabled={acting || starting}
                  why={acting ? `${copy.committing}…` : before}
                />
              )
            }
            pause={
              <PauseButton
                disabled={!waiting}
                why={acting ? `${copy.committing}…` : working}
                pending={pause.isPending}
                onPause={() => {
                  pause.mutate(undefined, { onSuccess: () => onPaused?.() });
                }}
              />
            }
            model={
              acting
                ? undefined
                : { choices: model.choices, picked: model.picked, onPick: model.setPicked }
            }
            after={commit}
          />
        ) : (
          ended
        )
      }
      panel={panel}
      tab={{ label: panelName ?? copy.panel, count: panelCount }}
    />
  );
}
