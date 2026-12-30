import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";

import { useCommitPlan } from "@/api/planning-queries";
import { resultsChatQuery, useTakeEnding, type ResultsChat } from "@/api/results-chat-queries";
import { isSaid, startedTitle, useStartedChat, type StartedChat } from "@/api/started-chats";
import { EditChanges, EditPrCard, PrLink } from "@/components/plan/edit-parts";
import { prState } from "@/components/plan/edit-state";
import { CommitButton } from "@/components/plan/session-actions";
import { SessionView } from "@/components/plan/session-view";
import { useSession, type SessionModel } from "@/components/plan/use-session";
import { EndingButton, EndingPanel } from "@/components/results-chat/ending-panel";
import { endingRows } from "@/components/results-chat/ending-rows";
import { ResultsEnded } from "@/components/results-chat/results-ended";
import { SubjectCrumbs } from "@/components/results-chat/subject-link";
import { ErrorState, Loading } from "@/components/states";
import { useAllowed } from "@/lib/access";
import { ANSWER_FIRST } from "@/lib/chat-questions";
import { useNarrow } from "@/lib/narrow";
import { PAGE_CLASSES } from "@/lib/page";
import { latestChanges } from "@/lib/plan-changes";
import { ENDING_ADMINS, ENDINGS, resultsOfChatKey } from "@/lib/results-chat";
import { openPrWhy } from "@/lib/session-outputs";
import { SessionVariantContext } from "@/lib/session-variant";
import { cn } from "@/lib/utils";

// A chat on results (docs/spec/experiments.md, A chat on the results; docs/spec/ui-chats.md, Chats), opened beside the
// Chats list: on a comparison, an experiment or a benchmark task. It starts as a discussion, with no panel. Once the
// agent proposes an ending, the panel says what it does and the composer's main button takes it (`ending-panel`): one
// that starts runs ends the chat; one that changes `.fact/` goes on here, where the page becomes AI edit's, with its
// diff, Open PR and the PR's card. Each ending taken is a row of the conversation (`ending-rows`).

const PLACEHOLDER = "Message the agent…";

/** Whether the person took an ending that changes `.fact/`: the live session says it, else what the chat recorded. */
function isChanging(chat: ResultsChat, live: SessionModel["live"]): boolean {
  if (live) return !live.discussing;
  return chat.taken != null && ENDINGS[chat.taken.name].changes;
}

/** What both phases of the page show. */
function usePage(chat: ResultsChat, model: SessionModel) {
  const { messages, rows } = endingRows(chat, model.messages);
  return {
    project: chat.project,
    title: chat.title,
    model: { ...model, messages },
    rows,
    crumbs: (
      <>
        <SubjectCrumbs project={chat.project} about={chat} />
        {chat.pr && (
          <>
            {" · "}
            <PrLink pr={chat.pr} />
          </>
        )}
      </>
    ),
    discardKey: chat.key ?? "",
  };
}

function Discussing({ chat, model }: { chat: ResultsChat; model: SessionModel }) {
  const take = useTakeEnding(model.runId);
  const narrow = useNarrow();
  const { live } = model;
  const offer = chat.offer ?? undefined;
  // a draft's proposal waits for nobody: its run ended
  const working = live?.state !== "waiting" || model.stale;
  const why = !model.going
    ? undefined
    : model.asked.length > 0
      ? ANSWER_FIRST
      : working
        ? "The agent is working: wait for its answer"
        : undefined;
  const button = (size?: "sm") =>
    offer ? <EndingButton offer={offer} why={why} take={take} size={size} /> : undefined;
  const page = usePage(chat, { ...model, actionError: model.actionError ?? take.error });
  return (
    <SessionView
      {...page}
      placeholder={PLACEHOLDER}
      sendPrimary={offer === undefined}
      commit={button()}
      ended={
        <ResultsEnded
          chat={chat}
          asked={model.asked}
          reading={model.reading}
          after={button()}
          refused={take.error}
        />
      }
      endedState={
        chat.state === "ended" && chat.taken ? { status: "passed", words: "Answered" } : undefined
      }
      panel={
        offer ? (
          <EndingPanel
            project={chat.project}
            offer={offer}
            live={model.going ? live?.state === "thinking" : undefined}
            foot={narrow ? button("sm") : undefined}
          />
        ) : undefined
      }
    />
  );
}

function Changing({ chat, model }: { chat: ResultsChat; model: SessionModel }) {
  const commit = useCommitPlan(model.runId);
  const { admin } = useAllowed();
  const { live, run } = model;
  const changes = latestChanges(run);
  const why = admin ? openPrWhy(live, model.stale) : ENDING_ADMINS;
  const ready = model.waiting && why === undefined;
  const open = () => {
    commit.mutate();
  };
  return (
    <SessionView
      {...usePage(chat, model)}
      placeholder={ready ? "Ask for another change…" : PLACEHOLDER}
      sendPrimary={!ready}
      actions={{
        onRetry: open,
        retrying: commit.isPending,
        refused: commit.error?.message,
        keepDone: false,
      }}
      tail={!model.going && <EditPrCard edit={chat} run={run} />}
      endedState={prState(chat)}
      commit={
        <CommitButton why={why} count={undefined} pending={commit.isPending} onCommit={open} />
      }
      ended={<ResultsEnded chat={chat} asked={model.asked} reading={model.reading} />}
      panelCount={changes.length}
      panel={
        <EditChanges
          changes={changes}
          live={model.going ? live?.state === "thinking" : undefined}
        />
      }
    />
  );
}

function Session({ chat, onAnswered }: { chat: ResultsChat; onAnswered: () => unknown }) {
  const first = useStartedChat(chat.key);
  const model = useSession(
    chat.project,
    chat.run_id ?? undefined,
    chat.state === "running" ? "running" : "finished",
    false,
    first,
  );
  // the ending proposed is the API's to work out (its runs, whether it can be taken), after each of the agent's answers
  const turns = model.live?.turns;
  useEffect(() => {
    if (turns) onAnswered();
  }, [turns, onAnswered]);
  const changing = isChanging(chat, model.live);
  return (
    <SessionVariantContext value={changing ? "results_change" : "results"}>
      {changing ? <Changing chat={chat} model={model} /> : <Discussing chat={chat} model={model} />}
    </SessionVariantContext>
  );
}

/** A chat just started here, as far as it is known before it is read. */
function startedResultsChat(
  project: string,
  key: string,
  started: StartedChat | undefined,
): ResultsChat | undefined {
  const about = resultsOfChatKey(key);
  if (!about || !isSaid(started)) return undefined;
  const title = startedTitle(started);
  return { project, ...about, title, key, state: "running", run_id: started.runId };
}

/** The chat on results of task `chatKey`, loaded: its session, else its loading or error state. */
export function ResultsChatPage({ project, chatKey }: { project: string; chatKey: string }) {
  const chat = useQuery(resultsChatQuery(project, chatKey));
  const started = useStartedChat(chatKey);
  const { refetch } = chat;
  const shown = chat.data ?? startedResultsChat(project, chatKey, started);
  return (
    <>
      {!shown && chat.isPending && <Loading label="Loading the chat…" size="page" />}
      {!chat.data && chat.isError && (
        <div className={cn("py-6", PAGE_CLASSES.wide)}>
          <ErrorState
            message="Could not load the chat"
            error={chat.error}
            onRetry={() => void refetch()}
          />
        </div>
      )}
      {shown && (
        // a new run is a new session: its composer and its reads start afresh
        <Session key={shown.run_id ?? "none"} chat={shown} onAnswered={refetch} />
      )}
    </>
  );
}
