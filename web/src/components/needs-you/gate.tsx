import { useId, useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { useAnswerGate } from "@/api/run-actions";
import { Icon } from "@/components/icons";
import type { IconName } from "@/lib/icons";
import { NeedsYouCard } from "@/components/needs-you/card";
import { DecisionCard, type ChoiceLabels } from "@/components/needs-you/gate-choice";
import { Asked, NoteField, type GateControls } from "@/components/needs-you/gate-fields";
import { GateChatButton } from "@/components/needs-you/gate-chat-button";
import { ConnectGateCard, ReviewGateCard } from "@/components/needs-you/gate-onboarding";
import { StopButton } from "@/components/needs-you/gate-stop";
import { useGateStop } from "@/components/needs-you/use-gate-stop";
import { Button } from "@/components/ui/button";
import { Kbd } from "@/components/ui/chip";
import { noteTooLong } from "@/lib/gate-note";

// A gate's card, by what it needs (docs/spec/ui-inbox.md, Needs you card): an action gate shows the
// steps, Done (with optional instructions) and Stop; an instruction gate the question, Answer (the answer) and Stop.
// Checks out of fixes show Try again (with optional instructions) and Stop. Done, Answer and Try again approve the gate with
// the text as its note, which resumes the run; Stop is the run page's Stop. Onboarding's two gates have cards of their
// own (`gate-onboarding.tsx`, by the `card` their details record). Any other gate with no need is a choice (a project's
// own): Approve and Decline, or the names its workflow gave them. Every card ends with Chat, which talks the gate through
// with an agent first (`GateChatButton`). The inbox drives it (its `a`/`x` keys and its own answer); everywhere else it
// answers the gate itself.

type HumanNeed = Schemas["HumanNeed"];

const FIELDS: Record<
  HumanNeed,
  { reason: string; label: string; placeholder: string; submit: string; icon: IconName }
> = {
  action: {
    reason: "Do this, then choose Done.",
    label: "Instructions (optional)",
    placeholder: "What you did or found, and what the agent should do next.",
    submit: "Done",
    icon: "done",
  },
  instruction: {
    reason: "The agent has a question.",
    label: "Your answer",
    placeholder: "Your answer",
    submit: "Answer",
    icon: "send",
  },
  retry: {
    reason: "The checks still fail: try again, or stop the run.",
    label: "Instructions (optional)",
    placeholder: "What the next fix session should know.",
    submit: "Try again",
    icon: "retry",
  },
};

/** Done or Answer, Stop, and Stop's form once opened. */
function NeedCard({
  need,
  question,
  runId,
  controls,
  chat,
}: {
  need: HumanNeed;
  question: string;
  runId: string | undefined;
  controls: GateControls;
  chat: ReactNode;
}) {
  const { answering, error, shortcuts = false } = controls;
  const form = useId();
  const stop = useGateStop(runId, controls);
  const fields = FIELDS[need];
  const unanswered = need === "instruction" && !controls.note.trim();
  const tooLong = noteTooLong(controls.note);
  const body = (
    <>
      <form
        id={form}
        className="flex flex-col gap-2"
        onSubmit={(event) => {
          event.preventDefault();
          if (!unanswered && !tooLong) controls.onDecide("approve");
        }}
      >
        <Asked text={question} />
        <NoteField label={fields.label} placeholder={fields.placeholder} controls={controls} />
      </form>
      {stop.panel}
    </>
  );
  const busy = answering !== undefined;
  return (
    <NeedsYouCard reason={fields.reason} body={body} error={error}>
      <Button
        writes
        type="submit"
        form={form}
        size="sm"
        disabled={busy || unanswered || tooLong}
        pending={answering === "approve"}
      >
        <Icon name={fields.icon} />
        {fields.submit} {shortcuts && <Kbd>a</Kbd>}
      </Button>
      {runId && <StopButton stop={stop} busy={busy} shortcuts={shortcuts} />}
      {chat}
    </NeedsYouCard>
  );
}

/** What a gate's details say beyond its need: its choice's button names, and an onboarding gate's card and project. */
export interface GateDetails extends ChoiceLabels {
  card?: Schemas["GateCard"] | null | undefined;
  subject?: string | null | undefined;
}

export function GateCard({
  question,
  need,
  details,
  runId,
  gateId,
  controls,
}: {
  question: string;
  /** What the gate needs (its `human_need`); none for a choice. */
  need: HumanNeed | null | undefined;
  /** A choice's own button names, or onboarding's own card. */
  details?: GateDetails | undefined;
  /** The gate's run, which Stop stops. */
  runId: string | null | undefined;
  /** The gate, which Chat talks through; none: no Chat. */
  gateId: string | null | undefined;
  controls: GateControls;
}) {
  const chat = runId && gateId ? <GateChatButton runId={runId} gateId={gateId} /> : null;
  if (need) {
    return (
      <NeedCard
        need={need}
        question={question}
        runId={runId ?? undefined}
        controls={controls}
        chat={chat}
      />
    );
  }
  if (details?.card === "review") {
    return (
      <ReviewGateCard
        question={question}
        approveLabel={details.approve_label}
        runId={runId ?? undefined}
        controls={controls}
        chat={chat}
      />
    );
  }
  if (details?.card === "connect") {
    return (
      <ConnectGateCard
        question={question}
        subject={details.subject}
        controls={controls}
        chat={chat}
      />
    );
  }
  return <DecisionCard question={question} labels={details} controls={controls} chat={chat} />;
}

/** A gate answered from where it shows: the run's page, its step's panel, its task's page. */
export function OwnGate({
  runId,
  gateId,
  question,
  need,
  details,
}: {
  runId: string;
  gateId: string;
  question: string;
  need: HumanNeed | null | undefined;
  details?: GateDetails | undefined;
}) {
  const answer = useAnswerGate(runId);
  const [note, setNote] = useState("");
  const controls: GateControls = {
    note,
    onNote: setNote,
    onDecide: (decision) => {
      answer.mutate({ gateId, decision, note: note.trim() });
    },
    answering: answer.isPending || answer.isSuccess ? answer.variables.decision : undefined,
    error: answer.error?.message,
  };
  return (
    <GateCard
      question={question}
      need={need}
      details={details}
      runId={runId}
      gateId={gateId}
      controls={controls}
    />
  );
}
