import { useEffect, useState, type ReactNode } from "react";

import { LIMITS } from "@/api/limits";
import { useCommitPlan } from "@/api/planning-queries";
import { useAnswerPart, type AnswerDrafts, type KeptDrafts } from "@/components/plan/answer-part";
import { ChatPanel } from "@/components/plan/chat-panel";
import type { ChatSource } from "@/components/plan/chat-source";
import { Composer } from "@/components/plan/composer";
import { Conversation } from "@/components/plan/conversation";
import { CreatedTasks } from "@/components/plan/created-tasks";
import { FirstMessage } from "@/components/plan/first-message";
import { PlanHeader } from "@/components/plan/plan-header";
import { PlanLayout } from "@/components/plan/plan-panel";
import { PrCard } from "@/components/plan/pr-card";
import { RestingComposer } from "@/components/plan/resting-composer";
import { CommitButton, DiscardButton, PauseButton } from "@/components/plan/session-actions";
import { useActionRows } from "@/components/plan/use-action-rows";
import { useOpenChat } from "@/components/plan/use-open-chat";
import { useSession, type SessionModel } from "@/components/plan/use-session";
import { ActionError } from "@/components/ui/action-error";
import { commitOf, type ChatCommit } from "@/lib/chat-commit";
import { useNarrowChat } from "@/lib/narrow";
import { endedWord, panelOf, prOf, type PanelTab } from "@/lib/open-chat";
import { withoutActionMessages } from "@/lib/session-action";

// The one page of every chat (docs/spec/ui-chats.md, What goes where): a full-page conversation beside a live panel,
// every action docked beside Send and the header holding none. What it shows follows what the chat holds
// (`lib/open-chat`): the panel's tabs, the commit and its words, the PR's card. `ChatSource` is what the chat is about
// and the API calls behind the actions.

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
        It replaced the message queued: only the last one runs.
      </p>
    )
  );
}

/** The composer while the chat's run goes. */
function GoingComposer({
  source,
  session,
  commit,
  main,
  mainOff,
  discards,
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
      onSend={(text) => {
        source.onSent?.();
        session.onSend(text);
      }}
      asking={{
        questions: session.asked,
        sent: stale || live?.queued != null,
        refused: session.send.isError,
        onAnswer: (answers) => {
          source.onSent?.();
          session.onAnswer(answers);
        },
      }}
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

/** What the page works with: the session, what the chat holds, its answer, its commit and the commit's rows. */
function useChat(source: ChatSource, keep: KeptDrafts) {
  const { project } = source;
  const session = useSession(
    project,
    source.runId,
    source.runStatus,
    source.offers,
    source.started,
    source.handed,
  );
  const { live, stale } = session;
  const chat = useOpenChat(source, session);
  const { answer, off } = useAnswerPart(source, session, chat, keep);
  const request = useCommitPlan(session.runId);
  const held = commitOf(chat, source.taskKey, live, stale);
  const commit = held && { ...held, why: source.refused ?? held.why ?? answer?.commitWhy };
  const commitNow = () => {
    if (answer?.commitWhy === undefined) request.mutate();
  };
  const action = useActionRows(session, {
    onRetry: commitNow,
    retrying: request.isPending || answer?.storing === true,
    refused: request.error?.message,
    words: commit?.words,
    detail: {
      tasks: <CreatedTasks project={project} proposal={chat.proposal} written={chat.written} />,
    },
  });
  const buttons = commit ? undefined : answer?.buttons;
  const main = commit ? (
    <CommitButton commit={commit} pending={request.isPending} onCommit={commitNow} />
  ) : (
    buttons?.()
  );
  const mainOff = commit ? commit.why !== undefined : !buttons || off;
  return { session, chat, answer, commit, action, buttons, main, mainOff };
}

/** A chat that has a run: going, or ended (`RestingComposer`). */
function Session({ source, keep }: { source: ChatSource; keep: KeptDrafts }) {
  const { project, onTurn } = source;
  const narrow = useNarrowChat();
  const { session, chat, answer, commit, action, buttons, main, mainOff } = useChat(source, keep);
  const { live, run, going, waiting, stale, starting, field } = session;
  const [picked, setPicked] = useState<PanelTab>();
  const turns = live?.turns;
  useEffect(() => {
    if (turns) onTurn?.();
  }, [turns, onTurn]);
  // a chat just started is ready for what the person wants to add
  useEffect(() => {
    if (starting) field.current?.focus();
  }, [starting, field]);

  const own = source.rows?.(session.messages) ?? { messages: session.messages, rows: [] };
  const pr = source.pr ?? prOf(run);
  const panel = panelOf(chat, going ? undefined : run);
  const discards = !source.discard.needsPlan || panel?.name === "Plan" || panel?.name === "Changes";
  const rest = !going && run ? source.rest(run) : undefined;
  return (
    <PlanLayout
      about={source.aboutRow}
      header={
        <PlanHeader
          project={project}
          title={source.title}
          crumbs={source.crumbs}
          run={run}
          session={live}
          started
          state={session.state}
          ended={going ? undefined : endedWord(run, { ...chat, pr })}
        />
      }
      conversation={
        <Conversation
          project={project}
          run={run}
          session={live}
          messages={withoutActionMessages(own.messages, run, action.action)}
          opening={source.opening}
          lead={source.lead}
          pending={session.pending}
          sentFiles={session.attached.sent}
          starting={starting}
          paused={session.state === "paused" ? run?.paused : undefined}
          cancelling={session.cancel.isPending}
          onCancel={session.onCancel}
          rows={[...action.rows, ...own.rows]}
          tail={
            <>
              {action.refused}
              {answer?.row}
              {!going && run && pr && (
                <PrCard pr={pr} title={chat.prTitle ?? `PR #${String(pr.number)}`} />
              )}
            </>
          }
        />
      }
      composer={
        going ? (
          <GoingComposer
            source={source}
            session={session}
            commit={commit}
            main={main}
            mainOff={mainOff}
            discards={discards}
            refusal={session.actionError ?? answer?.error ?? null}
            onPaused={() => {
              setPicked(undefined);
            }}
          />
        ) : (
          rest && (
            <RestingComposer
              key={rest} // discarded, its field takes the default message
              source={source}
              rest={rest}
              asked={session.asked}
              reading={session.reading}
              buttons={buttons}
              refusal={answer?.error ?? null}
              discards={discards}
            />
          )
        )
      }
      panel={
        panel && (
          <ChatPanel
            project={project}
            runId={session.runId}
            taskKey={source.taskKey}
            chat={chat}
            shape={panel}
            tab={picked}
            onTabChange={setPicked}
            answer={answer}
            editable={waiting && !stale}
            live={going ? live?.state === "thinking" : undefined}
            onAsk={session.append}
            foot={narrow && (going || rest === "draft") ? buttons?.("sm") : undefined}
          />
        )
      }
      tab={{ label: panel?.name ?? "Plan", count: panel?.count }}
    />
  );
}

/** A chat, whatever it is about and however it ends: its session, or, before it has a run, the message that starts it. */
export function ChatPage({ source }: { source: ChatSource }) {
  // above the session: the person's edit of an answer outlives a pause, after which another run takes over the page
  const keep = useState<AnswerDrafts>({});
  if (source.runId === undefined) return <FirstMessage source={source} />;
  // a new run is a new session: its composer and its reads start afresh
  return <Session key={source.runId} source={source} keep={keep} />;
}
