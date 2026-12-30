import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useState } from "react";

import type { Schemas } from "@/api/client";
import { gateChatQuery } from "@/api/gate-chat-queries";
import { useStartedChat } from "@/api/started-chats";
import { useTask } from "@/api/task-queries";
import { AnswerPanel } from "@/components/gate-chat/answer-panel";
import { AskedRow } from "@/components/gate-chat/asked-row";
import { GateButtons, GateRow } from "@/components/gate-chat/gate-buttons";
import { gateButtons, useGateSend, type GateSend } from "@/components/gate-chat/gate-send";
import { GateEnded, GateFirstMessage } from "@/components/gate-chat/gate-chat-start";
import { Planned } from "@/components/gate-chat/gate-plan";
import { TaskCrumbs } from "@/components/plan/plan-header";
import { SessionView } from "@/components/plan/session-view";
import { useSession } from "@/components/plan/use-session";
import { useStoredAnswer, type AnswerDraft } from "@/components/plan/use-stored-answer";
import { ErrorState, Loading } from "@/components/states";
import { ANSWER_FIRST } from "@/lib/chat-questions";
import { gateOfChatKey } from "@/lib/chats";
import type { GateAnswer } from "@/lib/gate-answer";
import { GATE_NOTE_MAX } from "@/lib/gate-note";
import { useNarrow } from "@/lib/narrow";
import { PAGE_CLASSES } from "@/lib/page";
import { latestChanges } from "@/lib/plan-changes";
import { isSettled } from "@/lib/planning-draft";
import { asProposal, hasPlan } from "@/lib/proposal";
import { outputData } from "@/lib/session-outputs";
import { SessionVariantContext } from "@/lib/session-variant";
import { cn } from "@/lib/utils";

// A gate's chat (docs/spec/asking-a-person.md, Talking it through; docs/spec/ui-chats.md, Chats), opened beside the
// Chats list: the session page's `gate` variant on the gate's chat run. Its first row is what the run asks. Once the
// agent proposes an answer, the panel shows it and the composer's main button sends it to the gate as the person's own,
// named as on the gate's card (`gate-buttons`); that ends the chat, and shows as a row of the conversation. Once the
// agent drafted a plan, the page is planning's instead (`Planned`): the plan's panel and Commit plan. Not started, and once its run ended while the gate waits, the person's message starts its run (`gate-chat-start`).

type GateChatOut = Schemas["GateChat"];

const PLACEHOLDER = "Message the agent…";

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

type Keep = [AnswerDraft, (draft: AnswerDraft) => void];

function Talking({ project, chat, keep }: { project: string; chat: GateChatOut; keep: Keep }) {
  const request = useGateSend(chat.gate_run_id, chat.gate_id);
  // the task the gate is about names its chat
  const task = useTask(chat.gate_project, chat.task_key).data;
  const title = [task?.title, chat.task_key].find(Boolean) ?? "";
  if (chat.run_id == null) {
    return <GateFirstMessage chat={chat} title={title} crumbs={<Crumbs chat={chat} />} />;
  }
  return <Session project={project} chat={chat} request={request} title={title} keep={keep} />;
}

function Session({
  project,
  chat,
  request,
  title,
  keep: [draft, onChange],
}: {
  project: string;
  chat: GateChatOut;
  request: GateSend;
  title: string;
  keep: Keep;
}) {
  const first = useStartedChat(chat.key);
  const model = useSession(
    project,
    chat.run_id ?? undefined,
    chat.running ? "running" : "finished",
    false,
    first,
  );
  const { live, run } = model;
  const narrow = useNarrow();
  // the live session's proposal, else the one stored on the run, unless Discard or the gate's answer settled it
  const settled = !model.going && isSettled(run);
  const proposal =
    asProposal(live?.output) ?? (settled ? undefined : asProposal(outputData(run, "proposal")));
  // until the session is read, whether it holds a plan is what the gate's chat said
  const read = model.going ? live !== undefined : run !== undefined;
  const planned =
    !settled && (read ? hasPlan(proposal, latestChanges(run).length) : chat.holds_plan);
  const gateAnswer = proposal?.gate_answer ?? undefined;
  const stored = useStoredAnswer<GateAnswer>({
    runId: model.runId,
    proposal,
    answer: gateAnswer,
    alone: !planned,
    editable: model.waiting && !model.stale,
    max: GATE_NOTE_MAX,
    withAnswer: (whole, answer) => ({ ...whole, gate_answer: answer }),
    keep: { draft, onChange },
  });
  const page = {
    project,
    title,
    crumbs: <Crumbs chat={chat} />,
    model,
    placeholder: PLACEHOLDER,
    lead: chat.question && <AskedRow question={chat.question} />,
  };
  if (planned)
    return (
      <SessionVariantContext value="gate_plan">
        <Planned page={page} chat={chat} proposal={proposal} stored={stored} />
      </SessionVariantContext>
    );
  // what was sent stays shown once the gate's answer settled the proposal
  const decision =
    gateAnswer?.decision ?? (request.sent?.button.send === "stop" ? "reject" : "approve");
  const proposed = gateAnswer !== undefined || request.sent !== undefined;
  const open = chat.gate_open && !request.isSuccess;
  const buttons = (size?: "sm") =>
    gateAnswer && open ? (
      <GateButtons
        buttons={gateButtons(chat.human_need, chat, gateAnswer.decision)}
        text={stored.instructions}
        why={model.asked.length > 0 ? ANSWER_FIRST : undefined}
        request={request}
        size={size}
      />
    ) : undefined;
  return (
    <SessionView
      {...page}
      sendPrimary={buttons() === undefined}
      discardKey=""
      discard={false}
      commit={buttons()}
      tail={<GateRow request={request} />}
      ended={
        <GateEnded
          key={settled ? "discarded" : "draft"} // discarded, its field takes the default message
          chat={chat}
          discarded={settled}
          asked={model.asked}
          reading={model.reading}
          buttons={buttons()}
        />
      }
      panel={
        proposed ? (
          <AnswerPanel
            need={chat.human_need}
            decision={decision}
            stored={gateAnswer ? stored : { ...stored, instructions: request.sent?.text ?? "" }}
            editable={open}
            live={model.going ? live?.state === "thinking" : undefined}
            foot={narrow ? buttons("sm") : undefined}
          />
        ) : undefined
      }
    />
  );
}

/** The gate's chat of `taskKey`, loaded: its session (`Talking`), else its loading or error state. */
export function GateChat({ project, taskKey }: { project: string; taskKey: string }) {
  const gate = gateOfChatKey(taskKey);
  const chat = useQuery({
    ...gateChatQuery(gate?.runId ?? "", gate?.gateId ?? ""),
    enabled: gate !== undefined,
  });
  // above the session: the person's edit outlives a pause, after which another run takes over the page
  const keep = useState<AnswerDraft>({});
  return (
    <SessionVariantContext value="gate">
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
      {chat.data && (
        // a new run is a new session: its composer and its reads start afresh
        <Talking key={chat.data.run_id ?? "none"} project={project} chat={chat.data} keep={keep} />
      )}
    </SessionVariantContext>
  );
}
