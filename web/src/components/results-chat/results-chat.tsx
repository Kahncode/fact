import { useQuery } from "@tanstack/react-query";

import type { Schemas } from "@/api/client";
import { resultsChatQuery, type ResultsChat } from "@/api/results-chat-queries";
import { isSaid, startedTitle, useStartedChat, type StartedChat } from "@/api/started-chats";
import { ChatPage } from "@/components/plan/chat-page";
import type { Rest } from "@/components/plan/chat-source";
import { PrLink } from "@/components/plan/pr-card";
import { restOfRun, useTaskChat } from "@/components/plan/use-task-chat";
import { endingRows } from "@/components/results-chat/ending-rows";
import { SubjectCrumbs } from "@/components/results-chat/subject-link";
import { ErrorState, Loading } from "@/components/states";
import { PAGE_CLASSES } from "@/lib/page";
import { endedInRuns, resultsOfChatKey } from "@/lib/results-chat";
import { cn } from "@/lib/utils";

// A chat on results (docs/spec/experiments.md, A chat on the results; docs/spec/ui-chats.md, Chats), opened beside the
// Chats list on the page of every chat (`ChatPage`): on a comparison, an experiment or a benchmark task. It goes on
// as a task's chat does (`useTaskChat`) and may hold what any chat does. Once the agent proposes an ending, the panel
// says what it does and the composer's main button takes it (`ending-button`): one that starts runs ends the chat; one
// that changes `.fact/` goes on here, to its PR. Each ending taken is a row of the conversation (`ending-rows`).

/**
 * Where the chat stands once `run`, its last, ended; none once an ending started its runs. The API's state counts its
 * earlier runs too, one of which may have opened its PR.
 */
function restOf(chat: ResultsChat, run: Schemas["RunDetail"]): Rest | undefined {
  if (endedInRuns(chat)) return undefined;
  if (chat.state === "draft") return "draft";
  if (chat.state === "open_pr") return "in_review";
  return chat.state === "ended" && chat.pr ? "committed" : restOfRun(run);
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
  const { project } = chat;
  const started = useStartedChat(chat.key);
  const { restart, discard, end } = useTaskChat(project, chat.key ?? "");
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
        offers: true,
        ends: "answer",
        pr: chat.pr ?? undefined,
        discard,
        end,
        rest: (run) => restOf(chat, run),
        restart: { ...restart, first: "" },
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
