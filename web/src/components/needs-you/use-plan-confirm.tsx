import { useQueryClient } from "@tanstack/react-query";
import { useState, type ReactNode } from "react";

import { gateChatQuery } from "@/api/gate-chat-queries";
import { DiscardPlan } from "@/components/needs-you/discard-plan";
import type { Decision } from "@/components/needs-you/gate-fields";

// An answer given on a gate's card ends the gate's chat, and discards the plan it holds: the person confirms first
// (docs/spec/planning-sessions.md, An answer). The chat is read as they answer, so a plan made meanwhile counts.

interface Answering {
  decision: Decision;
  send: () => void;
  /** Its chat is read, and holds a plan: the person is asked. */
  confirming: boolean;
}

/** Give a gate's answer through `ask`, which sends it at once, or once the person confirmed in `confirm`. */
export function usePlanConfirm(): {
  ask: (gate: { runId: string; gateId: string }, decision: Decision, send: () => void) => void;
  /** The decision whose chat is being read, or that the person is asked to confirm. */
  asking: Decision | undefined;
  /** The confirmation, for the card to show; none while nothing asks for it. */
  confirm: ReactNode;
} {
  const client = useQueryClient();
  const [answering, setAnswering] = useState<Answering>();
  const done = (send: () => void) => {
    setAnswering(undefined);
    send();
  };
  return {
    ask: ({ runId, gateId }, decision, send) => {
      setAnswering({ decision, send, confirming: false });
      client.query({ ...gateChatQuery(runId, gateId), staleTime: 0 }).then(
        (chat) => {
          if (chat.holds_plan) setAnswering({ decision, send, confirming: true });
          else done(send);
        },
        () => {
          done(send); // a gate with no chat (fact's own run), or one that cannot be read: the answer itself says so
        },
      );
    },
    asking: answering?.decision,
    confirm: answering?.confirming && (
      <DiscardPlan
        action="Answer the gate"
        pending={false}
        onConfirm={() => {
          done(answering.send);
        }}
        onCancel={() => {
          setAnswering(undefined);
        }}
      />
    ),
  };
}
