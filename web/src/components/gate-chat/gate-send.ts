import { useState } from "react";

import type { Schemas } from "@/api/client";
import { useAnswerGate, useStopRun } from "@/api/run-actions";
import { choiceWords, GATE_WORDS, STOP_WORDS, type ChoiceLabels } from "@/lib/answer-words";
import type { GateAnswer } from "@/lib/gate-answer";
import type { IconName } from "@/lib/icons";

// What sends a gate's chat's answer (docs/spec/ui-chats.md, An answer): its buttons, named as on the gate's card
// (`lib/answer-words`), and their request. They answer the gate as the card does (`POST /runs/{id}/gates/{gate}`);
// Stop the run is the run's Stop, with the panel's reason.

export interface GateButton {
  label: string;
  icon: IconName;
  variant: "default" | "secondary" | "destructive";
  send: GateAnswer["decision"] | "stop";
  /** It sends nothing without the panel's text: why not, while that is empty. */
  needsText?: string;
}

/** A gate's buttons for the agent's `decision`, the main one last. */
export function gateButtons(
  need: string | null | undefined,
  labels: ChoiceLabels | undefined,
  decision: GateAnswer["decision"],
): GateButton[] {
  if (!need) {
    const words = choiceWords(labels);
    const other = decision === "approve" ? "reject" : "approve";
    return [
      { ...words[other], variant: "secondary", send: other },
      { ...words[decision], variant: "default", send: decision },
    ];
  }
  if (decision === "reject") {
    const stop = { label: STOP_WORDS.inChat, icon: STOP_WORDS.icon };
    return [{ ...stop, variant: "destructive", send: "stop", needsText: "Give the reason first" }];
  }
  const word = GATE_WORDS[need as Schemas["HumanNeed"]];
  return [
    {
      label: word.label,
      icon: word.besideSend ?? word.icon,
      variant: "default",
      send: "approve",
      ...(need === "instruction" && { needsText: "Write your answer first" }),
    },
  ];
}

/** What the panel calls the answer's text: a choice's is a note, giving up's a reason. */
export function gateAnswerTitle(
  need: string | null | undefined,
  decision: GateAnswer["decision"],
): string {
  if (!need) return "Your note";
  return decision === "reject" ? "Reason" : "Your answer";
}

/** The request of a gate's chat's button: the answer, or the run's Stop; one of them at a time. */
export function useGateSend(runId: string, gateId: string) {
  const answer = useAnswerGate(runId);
  const stop = useStopRun(runId);
  const [sent, setSent] = useState<{ button: GateButton; text: string; at: number }>();
  const active = sent?.button.send === "stop" ? stop : answer;
  const send = (button: GateButton, text: string) => {
    setSent({ button, text, at: Date.now() });
    if (button.send === "stop") stop.mutate({ reason: text.trim(), force: false });
    else answer.mutate({ gateId, decision: button.send, note: text.trim() });
  };
  return {
    send,
    sent,
    isPending: sent !== undefined && active.isPending,
    isSuccess: sent !== undefined && active.isSuccess,
    error: sent === undefined ? null : active.error,
  };
}

export type GateSend = ReturnType<typeof useGateSend>;
