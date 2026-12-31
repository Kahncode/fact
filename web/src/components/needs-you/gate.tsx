import { useId, useState, type ReactNode } from "react";

import type { Schemas } from "@/api/client";
import { useAnswerGate } from "@/api/run-actions";
import { Icon } from "@/components/icons";
import { GATE_WORDS, type ChoiceLabels } from "@/lib/answer-words";
import { NeedsYouCard } from "@/components/needs-you/card";
import { DecisionCard } from "@/components/needs-you/gate-choice";
import { Asked, NoteField, type GateControls } from "@/components/needs-you/gate-fields";
import { GateChatButton } from "@/components/needs-you/gate-chat-button";
import { StopButton } from "@/components/needs-you/gate-stop";
import { AskSurface, QuestionOptions } from "@/components/plan/question-options";
import { useGateStop } from "@/components/needs-you/use-gate-stop";
import { usePlanConfirm } from "@/components/needs-you/use-plan-confirm";
import { Button } from "@/components/ui/button";
import { Kbd } from "@/components/ui/chip";
import { FieldHelp } from "@/components/ui/input";
import { useReadOnly } from "@/lib/access";
import { askedText, optionText, type QuestionOption } from "@/lib/chat-questions";
import { GATE_NOTE_MAX, noteTooLong } from "@/lib/gate-note";

// A gate's card, by what it needs (docs/spec/ui-inbox.md, Needs you card): an action gate shows the
// steps, Done (with optional instructions) and Stop; an instruction gate the question, Answer (the answer) and Stop. A
// question with options lists them as a chat does (`QuestionOptions`): one click answers, with what the field holds.
// Checks out of fixes show Try again (with optional instructions) and Stop. Done, Answer and Try again approve the gate with
// the text as its note, which resumes the run; Stop is the run page's Stop. A gate with no need is a choice (a project's
// own): Approve and Decline, or the names its workflow gave them. Every card ends with Chat, which talks the gate through
// with an agent first (`GateChatButton`). The inbox drives it (its `a`/`x` keys and its own answer); everywhere else it
// answers the gate itself.

type HumanNeed = Schemas["HumanNeed"];

const OPEN: readonly QuestionOption[] = [];
const OWN_WORDS = "Or answer in your own words…";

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
  retry: {
    reason: "The checks still fail: try again, or stop the run.",
    label: "Instructions (optional)",
    placeholder: "What the next fix session should know.",
  },
};

/**
 * The options of a question: one click answers with it, and with what the field holds. One whose whole answer is past
 * the API's limit is off until the field is shortened.
 */
function Options({
  options,
  controls,
}: {
  options: readonly QuestionOption[];
  controls: GateControls;
}) {
  const { note, answering, onDecide } = controls;
  const readOnly = useReadOnly();
  const answerOf = (option: QuestionOption) =>
    [optionText(option), note.trim()].filter(Boolean).join("\n");
  const tooLong = (option: QuestionOption) => noteTooLong(answerOf(option));
  return (
    <AskSurface>
      <QuestionOptions
        scope="Needs you"
        options={options}
        disabled={readOnly || answering !== undefined}
        blocked={tooLong}
        onPick={(option) => {
          onDecide("approve", answerOf(option));
        }}
      />
      {/* past the limit by itself, the field says so */}
      {!noteTooLong(note) && options.some(tooLong) && (
        <FieldHelp>
          {`With your answer, an option is over ${GATE_NOTE_MAX.toLocaleString("en-US")} characters: shorten your answer to pick it.`}
        </FieldHelp>
      )}
    </AskSurface>
  );
}

/** Done or Answer, Stop, and Stop's form once opened. */
function NeedCard({
  need,
  question,
  options,
  runId,
  stoppable,
  controls,
  chat,
}: {
  need: HumanNeed;
  question: string;
  options: readonly QuestionOption[];
  runId: string | undefined;
  stoppable: boolean;
  controls: GateControls;
  chat: ReactNode;
}) {
  const { answering, error, shortcuts = false } = controls;
  const form = useId();
  const stop = useGateStop(stoppable ? runId : undefined, controls);
  const fields = FIELDS[need];
  const unanswered = need === "instruction" && !controls.note.trim();
  const tooLong = noteTooLong(controls.note);
  const busy = answering !== undefined;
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
        {options.length > 0 && <Options options={options} controls={controls} />}
        <NoteField
          label={fields.label}
          placeholder={options.length > 0 ? OWN_WORDS : fields.placeholder}
          controls={controls}
        />
      </form>
      {stop.panel}
    </>
  );
  return (
    <NeedsYouCard
      reason={fields.reason}
      body={body}
      error={error}
      more={runId && stoppable && <StopButton stop={stop} busy={busy} shortcuts={shortcuts} />}
      chat={chat}
    >
      <Button
        writes
        type="submit"
        form={form}
        size="sm"
        disabled={busy || unanswered || tooLong}
        pending={answering === "approve"}
      >
        <Icon name={GATE_WORDS[need].icon} />
        {GATE_WORDS[need].label} {shortcuts && <Kbd>a</Kbd>}
      </Button>
    </NeedsYouCard>
  );
}

export function GateCard({
  question,
  need,
  options = OPEN,
  details,
  project,
  runId,
  gateId,
  stoppable = true,
  controls,
}: {
  question: string;
  /** What the gate needs (its `human_need`); none for a choice. */
  need: HumanNeed | null | undefined;
  /** The answers its question offers; none for an open one. */
  options?: readonly QuestionOption[] | undefined;
  /** A choice's own button names. */
  details?: ChoiceLabels | undefined;
  /** The gate's project, whose chat Chat opens; none until it is known: no Chat. */
  project: string | undefined;
  /** The gate's run, which Stop stops. */
  runId: string | null | undefined;
  /** The gate, which Chat talks through; none: no Chat. */
  gateId: string | null | undefined;
  /** Whether the run is there to stop: not once it failed, its question still open. */
  stoppable?: boolean | undefined;
  controls: GateControls;
}) {
  const chat = (
    <>
      {project && runId && gateId && (
        <GateChatButton
          project={project}
          gate={{ runId, gateId, question: askedText(question, options), labels: details }}
          typed={controls.note}
        />
      )}
      {controls.confirm}
    </>
  );
  if (need) {
    return (
      <NeedCard
        need={need}
        question={question}
        options={options}
        runId={runId ?? undefined}
        stoppable={stoppable}
        controls={controls}
        chat={chat}
      />
    );
  }
  return <DecisionCard question={question} labels={details} controls={controls} chat={chat} />;
}

/** A gate answered from where it shows: the run's page, its step's panel, its task's page. */
export function OwnGate({
  project,
  runId,
  gateId,
  question,
  need,
  options,
  details,
  stoppable,
}: {
  project: string | undefined;
  runId: string;
  gateId: string;
  question: string;
  need: HumanNeed | null | undefined;
  options?: readonly QuestionOption[] | undefined;
  details?: ChoiceLabels | undefined;
  stoppable?: boolean | undefined;
}) {
  const answer = useAnswerGate(runId);
  const { ask, asking, confirm } = usePlanConfirm();
  const [note, setNote] = useState("");
  const controls: GateControls = {
    note,
    onNote: setNote,
    onDecide: (decision, said = note) => {
      ask({ runId, gateId }, decision, () => {
        answer.mutate({ gateId, decision, note: said.trim() });
      });
    },
    answering: answer.isPending || answer.isSuccess ? answer.variables.decision : asking,
    confirm,
    error: answer.error,
  };
  return (
    <GateCard
      question={question}
      need={need}
      options={options}
      details={details}
      project={project}
      runId={runId}
      gateId={gateId}
      stoppable={stoppable}
      controls={controls}
    />
  );
}
