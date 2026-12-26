import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { gateChatQuery } from "@/api/gate-chat-queries";
import { useAnswerGate } from "@/api/run-actions";
import { useTask } from "@/api/task-queries";
import { AnswerPanel, type AnswerGate } from "@/components/gate-chat/answer-panel";
import { GateEnded, GateFirstMessage } from "@/components/gate-chat/gate-chat-start";
import { Planned } from "@/components/gate-chat/gate-plan";
import { ActionRow } from "@/components/plan/action-row";
import { TaskCrumbs } from "@/components/plan/plan-header";
import { SessionView } from "@/components/plan/session-view";
import { useSession } from "@/components/plan/use-session";
import { ErrorState, Loading } from "@/components/states";
import { ANSWER_FIRST } from "@/lib/chat-questions";
import { gateOfChatKey } from "@/lib/chats";
import type { ActionStep } from "@/lib/session-action";
import { PAGE_CLASSES } from "@/lib/page";
import { latestChanges } from "@/lib/plan-changes";
import { isSettled } from "@/lib/planning-draft";
import { asProposal, hasPlan } from "@/lib/proposal";
import { outputData } from "@/lib/session-outputs";
import { SessionVariantContext } from "@/lib/session-variant";
import { cn } from "@/lib/utils";

// A gate's chat (docs/spec/asking-a-person.md, Talking it through; docs/spec/ui-chats.md, Chats), opened beside the
// Chats list: the session page's `gate` variant on the gate's chat run. Its panel is the
// gate's question and the agent's proposed answer, which the person edits and sends to the gate as their own answer;
// that ends the chat, and shows as a row of the conversation. Once the agent drafted a plan, the page is planning's
// instead (`Planned`): the plan's panel and Commit plan. Before its first message, and once its run ended while the
// gate waits, the person's message starts its run (`gate-chat-start`).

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

/** Send answer as a row of the conversation: sending, failed with Try again, or sent. */
function AnswerRow({ answer }: { answer: AnswerGate }) {
  if (answer.isIdle) return null;
  const outcome = answer.isPending ? "running" : answer.isError ? "failed" : "done";
  const state = { running: "running", failed: "failed", done: "passed" } as const;
  const step: ActionStep = {
    step_id: "answer",
    label: "Send the answer to the gate",
    state: state[outcome],
    started_at: new Date(answer.submittedAt).toISOString(),
    error: answer.error?.message ?? null,
  };
  return (
    <ActionRow
      outcome={outcome}
      steps={[step]}
      onRetry={() => {
        answer.mutate(answer.variables);
      }}
      retrying={answer.isPending}
    />
  );
}

function Talking({ project, chat }: { project: string; chat: GateChatOut }) {
  const answer = useAnswerGate(chat.gate_run_id);
  // the task the gate is about names its chat
  const task = useTask(chat.gate_project, chat.task_key).data;
  const title = [task?.title, chat.task_key].find(Boolean) ?? "";
  if (chat.run_id == null) {
    const panel = (
      <AnswerPanel
        answer={answer}
        gateId={chat.gate_id}
        question={chat.question}
        open={chat.gate_open}
        proposal={undefined}
        live={undefined}
      />
    );
    return (
      <GateFirstMessage chat={chat} title={title} crumbs={<Crumbs chat={chat} />} panel={panel} />
    );
  }
  return <Session project={project} chat={chat} answer={answer} title={title} />;
}

function Session({
  project,
  chat,
  answer,
  title,
}: {
  project: string;
  chat: GateChatOut;
  answer: AnswerGate;
  title: string;
}) {
  const model = useSession(chat.run_id ?? undefined, chat.running ? "running" : "finished");
  const { live, run } = model;
  // the live session's proposal, else the one stored on the run, unless Discard or the gate's answer settled it
  const settled = !model.going && isSettled(run);
  const proposal =
    asProposal(live?.output) ?? (settled ? undefined : asProposal(outputData(run, "proposal")));
  const page = { project, title, crumbs: <Crumbs chat={chat} />, model, placeholder: PLACEHOLDER };
  // until the session is read, whether it holds a plan is what the gate's chat said
  const read = model.going ? live !== undefined : run !== undefined;
  const planned = read ? hasPlan(proposal, latestChanges(run).length) : chat.holds_plan;
  if (planned && !settled)
    return (
      <SessionVariantContext value="gate_plan">
        <Planned page={page} chat={chat} proposal={proposal} />
      </SessionVariantContext>
    );
  return (
    <SessionView
      {...page}
      sendPrimary
      discardKey=""
      discard={false}
      commit={null}
      tail={<AnswerRow answer={answer} />}
      ended={<GateEnded chat={chat} asked={model.asked} reading={model.reading} />}
      panel={
        <AnswerPanel
          answer={answer}
          gateId={chat.gate_id}
          question={chat.question}
          open={chat.gate_open}
          proposal={proposal?.gate_answer ?? undefined}
          live={model.going ? live?.state === "thinking" : undefined}
          why={model.asked.length > 0 ? ANSWER_FIRST : undefined}
        />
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
        <Talking key={chat.data.run_id ?? "none"} project={project} chat={chat.data} />
      )}
    </SessionVariantContext>
  );
}
