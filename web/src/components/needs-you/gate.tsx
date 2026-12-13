import { useId, useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { useAnswerGate } from "@/api/run-actions";
import { Icon } from "@/components/icons";
import { NeedsYouCard } from "@/components/needs-you/card";
import { LinkifiedText } from "@/components/linkified-text";
import { Writes } from "@/components/read-only";
import { StopForm } from "@/components/run/run-actions";
import { Button } from "@/components/ui/button";
import { Kbd } from "@/components/ui/chip";
import { Field } from "@/components/ui/input";
import { GATE_NOTE_MAX, noteTooLong } from "@/lib/gate-note";
import { Textarea } from "@/components/ui/textarea";

// A gate's card, by what it needs (docs/spec/11-ui-and-notifications.md, Needs you card): an action gate shows the
// steps, Done (with optional instructions) and Stop; an instruction gate the question, Answer (the answer) and Stop.
// Done and Answer approve the gate with the text as its note, which resumes the run; Stop is the run page's Stop. A gate
// asking no need (onboarding's, checks out of fixes) keeps Approve and Reject. The inbox drives it (its `a`/`x` keys and
// its own answer); everywhere else it answers the gate itself.

export type Decision = "approve" | "reject";
type HumanNeed = Schemas["HumanNeed"];

export interface GateControls {
  note: string;
  onNote: (note: string) => void;
  onDecide: (decision: Decision) => void;
  /** The decision being sent, until it settles; none while nothing is. */
  answering: Decision | undefined;
  error?: string | undefined;
  /** Show the inbox's keys on the buttons. */
  shortcuts?: boolean;
  /** Whether Stop's form is open (the inbox's `x` opens it), with its setter; the card keeps its own without them. */
  stopping?: boolean | undefined;
  onStopping?: ((open: boolean) => void) | undefined;
}

const FIELDS: Record<HumanNeed, { reason: string; label: string; placeholder: string }> = {
  action: {
    reason: "Do this, then choose Done.",
    label: "Instructions (optional)",
    placeholder: "What you did or found, and what the agent should do next.",
  },
  instruction: {
    reason: "The agent has a question.",
    label: "Your answer",
    placeholder: "Your answer",
  },
};

function NoteField({
  label,
  placeholder,
  controls,
}: {
  label: string;
  placeholder: string;
  controls: GateControls;
}) {
  return (
    <Field label={label} limit={{ value: controls.note, max: GATE_NOTE_MAX }}>
      <Writes className="flex w-full flex-col">
        {(readOnly) => (
          <Textarea
            value={controls.note}
            disabled={readOnly}
            onChange={(event) => {
              controls.onNote(event.target.value);
            }}
            rows={3}
            placeholder={placeholder}
          />
        )}
      </Writes>
    </Field>
  );
}

/** The question, the steps or the gate's summary, as the agent wrote it. */
function Asked({ text }: { text: string }) {
  return text ? (
    <p className="reading wrap-anywhere whitespace-pre-wrap">
      <LinkifiedText text={text} />
    </p>
  ) : null;
}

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
        <Icon name={need === "action" ? "done" : "send"} />
        {need === "action" ? "Done" : "Answer"} {shortcuts && <Kbd>a</Kbd>}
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

/** A gate asking no need (onboarding's, checks out of fixes): Approve or Reject, with a reply, as it always was. */
function DecisionCard({ question, controls }: { question: string; controls: GateControls }) {
  const { note, onDecide, answering, error, shortcuts = false } = controls;
  const form = useId();
  const blocked = answering !== undefined || noteTooLong(note);
  const body = (
    <form
      id={form}
      className="flex flex-col gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        if (!blocked) onDecide("approve");
      }}
    >
      <Asked text={question} />
      <NoteField
        label="Your answer"
        placeholder="Your answer, or why you reject it"
        controls={controls}
      />
    </form>
  );
  const decision = (value: Decision, label: ReactNode) => (
    <Button
      writes
      type={value === "approve" ? "submit" : "button"}
      form={value === "approve" ? form : undefined}
      size="sm"
      variant={value === "approve" ? "default" : "secondary"}
      disabled={blocked}
      pending={answering === value}
      onClick={
        value === "reject"
          ? () => {
              onDecide("reject");
            }
          : undefined
      }
    >
      {label}
    </Button>
  );
  return (
    <NeedsYouCard reason="The agent has a question." body={body} error={error}>
      {decision(
        "approve",
        <>
          <Icon name="approve" />
          Approve {shortcuts && <Kbd>a</Kbd>}
        </>,
      )}
      {decision(
        "reject",
        <>
          <Icon name="reject" />
          Reject {shortcuts && <Kbd>x</Kbd>}
        </>,
      )}
    </NeedsYouCard>
  );
}

export function GateCard({
  question,
  need,
  runId,
  controls,
}: {
  question: string;
  /** What the gate needs (its `human_need`); none for a gate asking no need. */
  need: HumanNeed | null | undefined;
  /** The gate's run, which Stop stops. */
  runId: string | null | undefined;
  controls: GateControls;
}) {
  return need ? (
    <NeedCard need={need} question={question} runId={runId ?? undefined} controls={controls} />
  ) : (
    <DecisionCard question={question} controls={controls} />
  );
}

/** A gate answered from where it shows: the run's page, its step's panel, its task's page. */
export function OwnGate({
  runId,
  gateId,
  question,
  need,
}: {
  runId: string;
  gateId: string;
  question: string;
  need: HumanNeed | null | undefined;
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
  return <GateCard question={question} need={need} runId={runId} controls={controls} />;
}
