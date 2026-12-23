import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { gateChatQuery } from "@/api/gate-chat-queries";
import { useAnswerGate } from "@/api/run-actions";
import { AnswerPanel, type AnswerGate } from "@/components/gate-chat/answer-panel";
import { GateEnded, GateFirstMessage } from "@/components/gate-chat/gate-chat-start";
import { ActionRow } from "@/components/plan/action-row";
import { SessionView } from "@/components/plan/session-view";
import { useSession } from "@/components/plan/use-session";
import { ErrorState, Loading } from "@/components/states";
import { gateOfChatKey } from "@/lib/chats";
import type { ActionStep } from "@/lib/session-action";
import { proposalOf } from "@/lib/gate-answer";
import { PAGE_CLASSES } from "@/lib/page";
import { SessionVariantContext } from "@/lib/session-variant";
import { cn } from "@/lib/utils";

// A gate's chat (docs/spec/asking-a-person.md, Talking it through; docs/spec/ui-chats.md, Chats), opened beside the
// Chats list: the session page's `gate` variant on the gate's chat run, read-only on the run's branch. Its panel is the
// gate's question and the agent's proposed answer, which the person edits and sends to the gate as their own answer;
// that ends the chat, and shows as a row of the conversation. Before its first message, and once its run ended while the
// gate waits, the person's message starts its run (`gate-chat-start`).

type GateChatOut = Schemas["GateChat"];

/** How often a going session's run and conversation are read again: no stream hint follows the factory's run. */
const POLL_MS = 3_000;

function Crumbs({ chat }: { chat: GateChatOut }) {
  return (
    <Link
      to="/projects/$project/runs/$runId"
      params={{ project: chat.gate_project, runId: chat.gate_run_id }}
      className="text-sage-ink hover:underline"
    >
      Gate {chat.gate_id} of its run
    </Link>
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
  const title = `Talk through gate ${chat.gate_id}`;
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
  const model = useSession(
    chat.run_id ?? undefined,
    chat.running ? "running" : "finished",
    POLL_MS,
  );
  const { live } = model;
  return (
    <SessionView
      project={project}
      title={title}
      crumbs={<Crumbs chat={chat} />}
      model={model}
      placeholder="Message the agent…"
      sendPrimary
      discardKey=""
      discard={false}
      commit={null}
      tail={<AnswerRow answer={answer} />}
      ended={<GateEnded chat={chat} />}
      panel={
        <AnswerPanel
          answer={answer}
          gateId={chat.gate_id}
          question={chat.question}
          open={chat.gate_open}
          proposal={proposalOf(live?.output)}
          live={model.going ? live?.state === "thinking" : undefined}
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
            message={`Could not load the gate's chat: ${chat.error.message}`}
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
