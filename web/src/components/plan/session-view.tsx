import type { ReactNode } from "react";

import { LIMITS } from "@/api/limits";
import { FillMain } from "@/components/fill-main";
import { Composer } from "@/components/plan/composer";
import { Conversation } from "@/components/plan/conversation";
import { PlanHeader } from "@/components/plan/plan-header";
import { PlanLayout } from "@/components/plan/plan-panel";
import { ModelPicker } from "@/components/plan/model-picker";
import { DiscardButton, PauseButton } from "@/components/plan/session-actions";
import type { SessionModel } from "@/components/plan/use-session";
import { Callout } from "@/components/ui/callout";
import { SessionVariantContext, useSessionCopy, type SessionVariant } from "@/lib/session-variant";

// The session page (docs/spec/ui-chats.md, Planning view; AI edit): a full-page conversation beside a
// live side panel, every action docked beside Send (Discard, Pause, Send, then the commit), each with its icon, and the
// header holding none. Planning, AI edit and a gate's chat are its variants (`SessionVariantContext`): each gives its panel, its
// commit and its words, the rest is this. Once the run ended, the variant's next actions take the composer's place.

/** The page itself, its variant given to every component in it. */
export function SessionMain({
  variant = "planning",
  children,
}: {
  variant?: SessionVariant;
  children: ReactNode;
}) {
  return (
    <SessionVariantContext value={variant}>
      <FillMain className="lg:flex-col">{children}</FillMain>
    </SessionVariantContext>
  );
}

interface Frame {
  project: string;
  title: string;
  /** Where the page is (`TaskCrumbs` on planning's). */
  crumbs: ReactNode;
  /** The side panel: planning's Spec and Tasks, AI edit's `.fact/` changes. */
  panel: ReactNode;
  /** The commit beside Send: Commit plan, Open PR. */
  commit: ReactNode;
}

/** A session that has a run: its conversation and, while the run goes, the composer, else `ended`. */
export function SessionView({
  project,
  title,
  crumbs,
  panel,
  commit,
  model,
  opening,
  guide,
  placeholder,
  sendPrimary,
  discardKey,
  discard = true,
  ended,
  empty,
  onPaused,
}: Frame & {
  model: SessionModel;
  /** A session task's first message, its body: the conversation starts with it. */
  opening?: string | undefined;
  guide: ReactNode;
  placeholder: string;
  /** Send is the bar's main action, until the session may commit. */
  sendPrimary: boolean;
  /** The task whose draft Discard deletes (on AI edit's page, the project's edit is); "": none (a gate's chat). */
  discardKey: string;
  /** Whether the session keeps a draft Discard deletes: a gate's chat has none, and ends with its gate. */
  discard?: boolean;
  ended: ReactNode;
  /** What a conversation without a message says. */
  empty?: ReactNode;
  onPaused?: () => void;
}) {
  const copy = useSessionCopy();
  const { live, waiting, pause, actionError } = model;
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
        />
      }
      conversation={
        <Conversation
          project={project}
          run={model.run}
          session={live}
          messages={model.messages}
          opening={opening}
          sending={model.send.isPending}
          onPick={model.append}
          onSend={model.onSend}
          pending={model.pending}
          cancelling={model.cancel.isPending}
          onCancel={model.onCancel}
          empty={empty && <li className="max-w-[72ch] text-sm text-muted-foreground">{empty}</li>}
        />
      }
      composer={
        model.going ? (
          <Composer
            project={project}
            guide={guide}
            value={model.composing}
            max={LIMITS.MessageIn.text}
            onChange={model.setComposing}
            onSend={model.onSend}
            canSend={model.canSend}
            sending={model.send.isPending}
            sendPrimary={sendPrimary}
            placeholder={placeholder}
            fieldRef={model.field}
            error={
              actionError ? (
                <Callout tone="error" role="alert">
                  {actionError.message}
                </Callout>
              ) : (
                model.replaced && (
                  <Callout role="status">
                    Your new message replaced the one queued: only the last one runs.
                  </Callout>
                )
              )
            }
            before={
              <>
                {discard && (
                  <DiscardButton
                    project={project}
                    taskKey={discardKey}
                    disabled={live?.state === "committing"}
                    why={`${copy.committing}…`}
                  />
                )}
                <PauseButton
                  disabled={!waiting}
                  why={working}
                  pending={pause.isPending}
                  onPause={() => {
                    pause.mutate(undefined, { onSuccess: () => onPaused?.() });
                  }}
                />
                <ModelPicker
                  choices={model.choices}
                  picked={model.picked}
                  onPick={model.setPicked}
                />
              </>
            }
            after={commit}
          />
        ) : (
          ended
        )
      }
      panel={panel}
    />
  );
}

/**
 * A session before its first message (New task; AI edit opened with a message to send): an empty conversation and a
 * composer whose Send starts the session; Discard, Pause and the commit are off until then.
 */
export function FirstMessage({
  project,
  title,
  crumbs,
  panel,
  commit,
  value,
  max,
  onChange,
  onSend,
  pending,
  error,
  empty,
  guide,
  placeholder,
  picker,
}: Frame & {
  /** The model picker, after Discard and Pause, when the chat offers choices. */
  picker?: ReactNode;
  value: string;
  /** The API's longest first message (`LIMITS`), of the call Send makes. */
  max: number;
  onChange: (text: string) => void;
  onSend: (text: string) => void;
  pending: boolean;
  error: Error | null;
  /** What the empty conversation says. */
  empty: ReactNode;
  guide: ReactNode;
  placeholder: string;
}) {
  const before = "Nothing exists before your first message";
  return (
    <PlanLayout
      header={
        <PlanHeader
          project={project}
          title={title}
          crumbs={crumbs}
          run={undefined}
          session={undefined}
        />
      }
      conversation={
        <Conversation
          project={project}
          run={undefined}
          session={undefined}
          messages={[]}
          sending={pending}
          onPick={onChange}
          onSend={onChange}
          empty={<li>{empty}</li>}
        />
      }
      composer={
        <Composer
          project={project}
          guide={guide}
          value={value}
          max={max}
          onChange={onChange}
          onSend={onSend}
          canSend
          sending={pending}
          sendPrimary
          placeholder={placeholder}
          error={
            error && (
              <Callout tone="error" role="alert">
                Could not start the session: {error.message}
              </Callout>
            )
          }
          before={
            <>
              <DiscardButton project={project} taskKey="" disabled why={before} />
              <PauseButton disabled why={before} pending={false} onPause={() => undefined} />
              {picker}
            </>
          }
          after={commit}
        />
      }
      panel={panel}
    />
  );
}
