import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { gateChatQuery } from "@/api/gate-chat-queries";
import { useStartedChat } from "@/api/started-chats";
import { useTask } from "@/api/task-queries";
import { HELP_ANSWER } from "@/components/agent-prompt/default-messages";
import { AskedRow } from "@/components/gate-chat/asked-row";
import { ChatPage } from "@/components/plan/chat-page";
import { TaskCrumbs } from "@/components/plan/plan-header";
import { restOfRun, useTaskChat } from "@/components/plan/use-task-chat";
import { Empty, ErrorState, Loading } from "@/components/states";
import { gateOfChatKey } from "@/lib/chats";
import { PAGE_CLASSES } from "@/lib/page";
import { cn } from "@/lib/utils";

// A gate's chat (docs/spec/asking-a-person.md, Talking it through; docs/spec/ui-chats.md, Chats), opened beside the
// Chats list on the page of every chat (`ChatPage`): its first row is what the run asks, and it ends with the gate's
// answer, sent as the person's own, or with a plan about the gated run's task. It goes on as a task's chat does
// (`useTaskChat`), but only while its gate waits.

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

function Talking({ project, chat }: { project: string; chat: GateChatOut }) {
  const started = useStartedChat(chat.key);
  const { restart, discard, end } = useTaskChat(chat.project, chat.key);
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
        offers: true,
        ends: "answer",
        discard: { ...discard, needsPlan: true }, // its answer ends with its gate
        end,
        rest: (run) => (chat.gate_open ? restOfRun(run) : undefined),
        restart: { ...restart, first: HELP_ANSWER },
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
