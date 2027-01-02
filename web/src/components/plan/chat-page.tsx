import { useEffect, useState } from "react";

import { useCommitPlan } from "@/api/planning-queries";
import { useAnswerPart, type AnswerDrafts, type KeptDrafts } from "@/components/plan/answer-part";
import { ChatPanel } from "@/components/plan/chat-panel";
import type { ChatSource } from "@/components/plan/chat-source";
import { Conversation } from "@/components/plan/conversation";
import { CreatedTasks } from "@/components/plan/created-tasks";
import { FirstMessage } from "@/components/plan/first-message";
import { GoingComposer } from "@/components/plan/going-composer";
import { PlanHeader } from "@/components/plan/plan-header";
import { PlanLayout } from "@/components/plan/plan-panel";
import { PrCard } from "@/components/plan/pr-card";
import { requestRows } from "@/components/plan/request-rows";
import { RestingComposer } from "@/components/plan/resting-composer";
import { CommitButton } from "@/components/plan/session-actions";
import { useActionRows } from "@/components/plan/use-action-rows";
import { endChatPart } from "@/components/plan/end-chat-part";
import { useOpenChat } from "@/components/plan/use-open-chat";
import { useSession } from "@/components/plan/use-session";
import { commitOf } from "@/lib/chat-commit";
import { useNarrowChat } from "@/lib/narrow";
import { endedWord, panelOf, prOf, type PanelTab } from "@/lib/open-chat";
import { withoutActionMessages } from "@/lib/session-action";

// The one page of every chat (docs/spec/ui-chats.md, What goes where): a full-page conversation beside a live panel,
// every action docked beside Send and the header holding none. What it shows follows what the chat holds
// (`lib/open-chat`): the panel's tabs, the commit and its words, the PR's card. `ChatSource` is what the chat is about
// and the API calls behind the actions.

/** What the page works with: the session, what the chat holds, its answer, its commit and the commit's rows. */
function useChat(source: ChatSource, keep: KeptDrafts) {
  const { project } = source;
  const session = useSession(
    project,
    source.runId,
    source.runStatus,
    source.offers,
    source.started,
  );
  const { live, stale } = session;
  const chat = useOpenChat(source, session);
  const { answer, off } = useAnswerPart(source, session, chat, keep);
  const request = useCommitPlan(session.runId);
  const { rest, row: end, offer } = endChatPart(source, session, chat);
  // what the agent offers takes the commit's place, which has nothing to write
  const held = offer ? undefined : commitOf(chat, source.taskKey, live, stale);
  const commit = held && { ...held, why: held.why ?? answer?.commitWhy };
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
  const buttons = commit ? undefined : (offer?.buttons ?? answer?.buttons);
  const main = commit ? (
    <CommitButton commit={commit} pending={request.isPending} onCommit={commitNow} />
  ) : (
    buttons?.()
  );
  const mainOff = commit ? commit.why !== undefined : offer ? offer.off : !buttons || off;
  return { session, chat, answer, commit, action, buttons, main, mainOff, rest, end };
}

/** A chat that has a run: going, or ended (`RestingComposer`). */
function Session({ source, keep }: { source: ChatSource; keep: KeptDrafts }) {
  const { project, onTurn } = source;
  const narrow = useNarrowChat();
  const { session, chat, answer, commit, action, buttons, main, mainOff, rest, end } = useChat(
    source,
    keep,
  );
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
          rows={[...action.rows, ...own.rows, ...requestRows(session.requests?.acts ?? [])]}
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
            end={end}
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
              requests={session.requests}
              reading={session.reading}
              buttons={buttons}
              refusal={answer?.error ?? null}
              discards={discards}
              end={end}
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
