import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { gateChatQuery, useStartGateChat } from "@/api/gate-chat-queries";
import { LIMITS } from "@/api/limits";
import { useDiscardDraft } from "@/api/planning-queries";
import { useStartedChat } from "@/api/started-chats";
import { useTask } from "@/api/task-queries";
import { HELP_ANSWER } from "@/components/agent-prompt/default-messages";
import { AskedRow } from "@/components/gate-chat/asked-row";
import { ChatPage } from "@/components/plan/chat-page";
import type { Rest } from "@/components/plan/chat-source";
import { TaskCrumbs } from "@/components/plan/plan-header";
import { Empty, ErrorState, Loading } from "@/components/states";
import { gateOfChatKey } from "@/lib/chats";
import { prOf } from "@/lib/open-chat";
import { PAGE_CLASSES } from "@/lib/page";
import { isSettled } from "@/lib/planning-draft";
import { cn } from "@/lib/utils";

// A gate's chat (docs/spec/asking-a-person.md, Talking it through; docs/spec/ui-chats.md, Chats), opened beside the
// Chats list on the page of every chat (`ChatPage`): its first row is what the run asks, and it ends with the gate's
// answer, sent as the person's own, or with a plan about the gated run's task. Not started, and once its run ended
// while the gate waits, the person's message starts its run.

type GateChatOut = Schemas["GateChat"];

function Crumbs({ chat }: { chat: GateChatOut }) {
  return (
    <>
      <TaskCrumbs project={chat.gate_project} taskKey={chat.task_key} />
      {" / "}
      <Link
        to="/projects/$project/runs/$runId"
        params={{ project: chat.gate_project, runId: chat.gate_run_id }}
        className="text-sage-ink hover:underline"
      >
        The run&apos;s question
      </Link>
    </>
  );
}

/** Where the chat stands once `run` ended: it goes on only while its gate waits. */
function restOf(chat: GateChatOut, run: Schemas["RunDetail"]): Rest | undefined {
  if (!chat.gate_open) return undefined;
  if (isSettled(run)) return "afresh";
  if (run.outcome !== "succeeded") return "draft";
  return prOf(run)?.state === "open" ? "in_review" : "committed";
}

function Talking({ project, chat }: { project: string; chat: GateChatOut }) {
  const { gate_run_id: runId, gate_id: gateId } = chat;
  const started = useStartedChat(chat.key);
  const start = useStartGateChat();
  const discard = useDiscardDraft(chat.project);
  // the task the gate is about names its chat
  const task = useTask(chat.gate_project, chat.task_key).data;
  return (
    <ChatPage
      source={{
        project,
        about: { subject: "gate", gate: chat },
        taskKey: chat.task_key,
        title: [task?.title, chat.task_key].find(Boolean) ?? "",
        crumbs: <Crumbs chat={chat} />,
        lead: chat.question && <AskedRow question={chat.question} />,
        empty: !chat.question && (
          <Empty title="The run asks" sketch="cups" size="section">
            Talk it through before you answer.
          </Empty>
        ),
        runId: chat.run_id ?? undefined,
        runStatus: chat.running ? "running" : "finished",
        started,
        offers: false,
        ends: () => "answer",
        discard: {
          go: (onDone) => {
            discard.mutate(chat.key, { onSuccess: onDone });
          },
          isPending: discard.isPending,
          error: discard.error,
          needsPlan: true, // its answer ends with its gate
        },
        rest: (run) => restOf(chat, run),
        restart: {
          send: ({ text, answers, files }, onRefused) => {
            start.mutate({ runId, gateId, message: text, answers, files }, { onError: onRefused });
          },
          isPending: start.isPending,
          error: start.error,
          max: LIMITS.GateChatIn.message,
          prepares: () => ({ chat: "gate", runId, gateId }),
          first: HELP_ANSWER,
        },
      }}
    />
  );
}

/** The gate's chat of `taskKey`, loaded: its page (`Talking`), else its loading or error state. */
export function GateChat({ project, taskKey }: { project: string; taskKey: string }) {
  const gate = gateOfChatKey(taskKey);
  const chat = useQuery({
    ...gateChatQuery(gate?.runId ?? "", gate?.gateId ?? ""),
    enabled: gate !== undefined,
  });
  return (
    <>
      {chat.isPending && <Loading label="Loading the chat…" size="page" />}
      {chat.isError && (
        <div className={cn("py-6", PAGE_CLASSES.wide)}>
          <ErrorState
            message="Could not load the gate's chat"
            error={chat.error}
            onRetry={() => void chat.refetch()}
          />
        </div>
      )}
      {chat.data && <Talking project={project} chat={chat.data} />}
    </>
  );
}
