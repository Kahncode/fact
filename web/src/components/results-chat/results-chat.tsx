import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { LIMITS } from "@/api/limits";
import {
  resultsChatQuery,
  useDiscardResultsChat,
  useStartResultsChat,
  type ResultsChat,
} from "@/api/results-chat-queries";
import { isSaid, startedTitle, useStartedChat, type StartedChat } from "@/api/started-chats";
import { ChatPage } from "@/components/plan/chat-page";
import type { Rest } from "@/components/plan/chat-source";
import { PrLink } from "@/components/plan/pr-card";
import { endingRows } from "@/components/results-chat/ending-rows";
import { SubjectCrumbs } from "@/components/results-chat/subject-link";
import { ErrorState, Loading } from "@/components/states";
import { useAllowed } from "@/lib/access";
import type { ChatEnds } from "@/lib/open-chat";
import { PAGE_CLASSES } from "@/lib/page";
import { ENDING_ADMINS, ENDINGS, resultsOfChatKey } from "@/lib/results-chat";
import { cn } from "@/lib/utils";

// A chat on results (docs/spec/experiments.md, A chat on the results; docs/spec/ui-chats.md, Chats), opened beside the
// Chats list on the page of every chat (`ChatPage`): on a comparison, an experiment or a benchmark task. It starts as a
// discussion. Once the agent proposes an ending, the panel says what it does and the composer's main button takes it
// (`ending-button`): one that starts runs ends the chat; one that changes `.fact/` goes on here, to its PR. Each ending
// taken is a row of the conversation (`ending-rows`).

/** What the chat is to end in: a PR once the person took an ending that changes `.fact/`, which its session says. */
function endsIn(chat: ResultsChat, live: Schemas["SessionStatus"] | undefined): ChatEnds {
  const changing = live ? !live.discussing : chat.taken != null && ENDINGS[chat.taken.name].changes;
  return changing ? "fact_pr" : "answer";
}

/** Where the chat stands once no run of it goes; none once an ending started its runs, or it was discarded. */
function restOf({ state, pr }: ResultsChat): Rest | undefined {
  if (state === "draft") return "draft";
  if (state === "open_pr") return "in_review";
  return state === "ended" && pr ? "committed" : undefined;
}

function Crumbs({ chat }: { chat: ResultsChat }) {
  return (
    <>
      <SubjectCrumbs project={chat.project} about={chat} />
      {chat.pr && (
        <>
          {" · "}
          <PrLink pr={chat.pr} />
        </>
      )}
    </>
  );
}

function Discussing({ chat, onAnswered }: { chat: ResultsChat; onAnswered: () => unknown }) {
  const { project, subject, name } = chat;
  const started = useStartedChat(chat.key);
  const start = useStartResultsChat(project);
  const navigate = useNavigate();
  const discard = useDiscardResultsChat(project);
  const { admin } = useAllowed();
  return (
    <ChatPage
      source={{
        project,
        about: { subject: "results", results: chat },
        taskKey: chat.key ?? "",
        title: chat.title,
        crumbs: <Crumbs chat={chat} />,
        runId: chat.run_id ?? undefined,
        runStatus: chat.state === "running" ? "running" : "finished",
        started,
        offers: false,
        ends: (live) => endsIn(chat, live),
        refused: admin ? undefined : ENDING_ADMINS,
        pr: chat.pr ?? undefined,
        discard: {
          go: (onDone) => {
            discard.mutate(chat.key ?? "", { onSuccess: onDone });
          },
          isPending: discard.isPending,
          error: discard.error,
        },
        rest: () => restOf(chat),
        restart: {
          send: ({ text, answers, files }, onRefused) => {
            start.mutate(
              { subject, name, message: text, answers, files },
              {
                // a follow-up once its PR merged or closed is the subject's next chat
                onSuccess: ({ key }) => {
                  if (key !== chat.key)
                    void navigate({
                      to: "/projects/$project/chats/$key",
                      params: { project, key },
                    });
                },
                onError: onRefused,
              },
            );
          },
          isPending: start.isPending,
          error: start.error,
          // a message continuing an open PR is its run's instructions, whose limit is lower
          max:
            chat.state === "open_pr" ? LIMITS.RunStart.instructions : LIMITS.ResultsChatIn.message,
          prepares: () => undefined,
          first: "",
        },
        rows: (messages) => endingRows(chat, messages),
        // the ending proposed is the API's to work out: its runs, whether it can be taken
        onTurn: onAnswered,
      }}
    />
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

/** The chat on results of task `chatKey`, loaded: its page, else its loading or error state. */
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
      {shown && <Discussing chat={shown} onAnswered={refetch} />}
    </>
  );
}
