import { useId, useState } from "react";

import type { Schemas } from "@/api/client";
import { useAnswerGate } from "@/api/run-actions";
import { Icon } from "@/components/icons";
import type { IconName } from "@/lib/icons";
import { NeedsYouCard } from "@/components/needs-you/card";
import { DecisionCard, type ChoiceLabels } from "@/components/needs-you/gate-choice";
import { Asked, NoteField, type GateControls } from "@/components/needs-you/gate-fields";
import { StopForm } from "@/components/run/run-actions";
import { Button } from "@/components/ui/button";
import { Kbd } from "@/components/ui/chip";
import { noteTooLong } from "@/lib/gate-note";

// A gate's card, by what it needs (docs/spec/11-ui-and-notifications.md, Needs you card): an action gate shows the
// steps, Done (with optional instructions) and Stop; an instruction gate the question, Answer (the answer) and Stop.
// Checks out of fixes show Try again (with optional instructions) and Stop. Done, Answer and Try again approve the gate with
// the text as its note, which resumes the run; Stop is the run page's Stop. A gate with no need is a choice (onboarding's,
// a project's own): Approve and Decline, or the names its workflow gave them. The inbox drives it (its `a`/`x` keys and its
// own answer); everywhere else it answers the gate itself.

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
}: {
  need: HumanNeed;
  question: string;
  runId: string | undefined;
  controls: GateControls;
}) {
  const { answering, error, shortcuts = false } = controls;
  const form = useId();
  const [ownStopping, setOwnStopping] = useState(false);
  const [notice, setNotice] = useState<string>();
  const stopping = controls.stopping ?? ownStopping;
  const setStopping = controls.onStopping ?? setOwnStopping;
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
      {stopping && runId && (
        <StopForm
          runId={runId}
          onDone={(message) => {
            setStopping(false);
            setNotice(message);
          }}
        />
      )}
      {notice && (
        <p role="status" className="text-sm text-muted-foreground">
          {notice}
        </p>
      )}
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
      {runId && (
        <Button
          writes
          type="button"
          size="sm"
          variant="destructive"
          disabled={busy || stopping}
          onClick={() => {
            setStopping(true);
          }}
        >
          <Icon name="stop" />
          Stop {shortcuts && <Kbd>x</Kbd>}
        </Button>
      )}
    </NeedsYouCard>
  );
}

export function GateCard({
  question,
  need,
  labels,
  runId,
  controls,
}: {
  question: string;
  /** What the gate needs (its `human_need`); none for a choice. */
  need: HumanNeed | null | undefined;
  /** A choice's own button names. */
  labels?: ChoiceLabels | undefined;
  /** The gate's run, which Stop stops. */
  runId: string | null | undefined;
  controls: GateControls;
}) {
  return need ? (
    <NeedCard need={need} question={question} runId={runId ?? undefined} controls={controls} />
  ) : (
    <DecisionCard question={question} labels={labels} controls={controls} />
  );
}

/** A gate answered from where it shows: the run's page, its step's panel, its task's page. */
export function OwnGate({
  runId,
  gateId,
  question,
  need,
  labels,
}: {
  runId: string;
  gateId: string;
  question: string;
  need: HumanNeed | null | undefined;
  labels?: ChoiceLabels | undefined;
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
    <GateCard question={question} need={need} labels={labels} runId={runId} controls={controls} />
  );
}
