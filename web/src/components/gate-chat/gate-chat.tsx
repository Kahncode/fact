import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";

import type { Schemas } from "@/api/client";
import { gateChatQuery, useOpenGateChat } from "@/api/gate-chat-queries";
import { AnswerPanel } from "@/components/gate-chat/answer-panel";
import { Icon } from "@/components/icons";
import { SessionView } from "@/components/plan/session-view";
import { useSession } from "@/components/plan/use-session";
import { ErrorState, Loading } from "@/components/states";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { gateOfChatKey } from "@/lib/chats";
import { proposalOf } from "@/lib/gate-answer";
import { PAGE_CLASSES } from "@/lib/page";
import { SessionVariantContext } from "@/lib/session-variant";
import { cn } from "@/lib/utils";

// A gate's chat (docs/spec/asking-a-person.md, Talking it through; docs/spec/ui-chats.md, Chats), opened beside the
// Chats list: the session page's `gate` variant on the gate's chat run, read-only on the run's branch. Its panel is the
// gate's question and the agent's proposed answer, which the person edits and sends to the gate as their own answer;
// that ends the chat. With no session going, Chat opens it again while the gate waits.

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

/** What takes the composer's place once no session goes: the gate answered, or Chat to open it again. */
function Ended({ chat }: { chat: GateChatOut }) {
  const open = useOpenGateChat();
  if (!chat.gate_open) {
    return <Callout role="status">The gate is answered: this chat is over.</Callout>;
  }
  return (
    <div className="flex flex-col gap-2">
      <Callout role="status">
        No session goes now. Chat starts it again, with the conversation so far.
      </Callout>
      <div>
        <Button
          writes
          size="sm"
          pending={open.isPending}
          onClick={() => {
            open.mutate({ runId: chat.gate_run_id, gateId: chat.gate_id });
          }}
        >
          <Icon name="ai" />
          Chat
        </Button>
      </div>
      {open.error && (
        <p role="alert" className="text-sm text-status-failed">
          Could not open the chat: {open.error.message}
        </p>
      )}
    </div>
  );
}

function Talking({ project, chat }: { project: string; chat: GateChatOut }) {
  const model = useSession(
    chat.run_id ?? undefined,
    chat.running ? "running" : "finished",
    POLL_MS,
  );
  const { live } = model;
  return (
    <SessionView
      project={project}
      title={`Talk through gate ${chat.gate_id}`}
      crumbs={<Crumbs chat={chat} />}
      model={model}
      guide={
        <Callout role="status">
          The agent reads the run's branch and changes nothing. Send its answer from the panel once
          it suits you.
        </Callout>
      }
      placeholder="Ask the agent…"
      sendPrimary
      discardKey=""
      discard={false}
      empty="The agent reads the run and the gate, and speaks first."
      commit={null}
      ended={<Ended chat={chat} />}
      panel={
        <AnswerPanel
          gateRunId={chat.gate_run_id}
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
