import { useId, useState } from "react";

import type { useAnswerGate } from "@/api/run-actions";
import { Icon } from "@/components/icons";
import { Asked } from "@/components/needs-you/gate-fields";
import { PlanPanel } from "@/components/plan/plan-panel";
import { WhyOff } from "@/components/plan/session-actions";
import { Button } from "@/components/ui/button";
import { Callout } from "@/components/ui/callout";
import { Heading } from "@/components/ui/heading";
import { Field } from "@/components/ui/input";
import { Segmented } from "@/components/ui/segmented";
import { Textarea } from "@/components/ui/textarea";
import { Writes } from "@/components/read-only";
import type { GateAnswer } from "@/lib/gate-answer";
import { GATE_NOTE_MAX, noteTooLong } from "@/lib/gate-note";

// A gate's chat's panel (docs/spec/asking-a-person.md, Talking it through): what the gate asks, and the answer the
// agent proposes, its decision and its instructions for the run, which the person edits and sends as their own answer
// to the gate (`POST /runs/{id}/gates/{gate}`, as the gate's card does). The proposal fills the fields until the person
// edits them; a newer proposal then waits, offered with Use the new proposal. Sending answers the gate, which ends the
// chat; the request shows as a row of the conversation (`AnswerRow`), its failure with Try again.

/** Send answer's request: the chat's own, so its row in the conversation follows it. */
export type AnswerGate = ReturnType<typeof useAnswerGate>;

/** A gate's answer, as the person edits it: go on or decline, and the instructions for the run. */
export function AnswerFields({
  answer,
  rows,
  disabled = false,
  onDecision,
  onInstructions,
}: {
  answer: GateAnswer;
  rows: number;
  disabled?: boolean;
  onDecision: (decision: GateAnswer["decision"]) => void;
  onInstructions: (instructions: string) => void;
}) {
  return (
    <>
      <Segmented
        label="Decision"
        segments={[
          { id: "approve", label: "Go on" },
          { id: "reject", label: "Decline" },
        ]}
        value={answer.decision}
        disabled={disabled}
        onChange={onDecision}
      />
      <Field
        label="Instructions for the run"
        limit={{ value: answer.instructions, max: GATE_NOTE_MAX }}
      >
        <Writes className="flex w-full flex-col">
          {(readOnly) => (
            <Textarea
              value={answer.instructions}
              disabled={readOnly || disabled}
              rows={rows}
              placeholder="What the run's next session should do"
              onChange={(event) => {
                onInstructions(event.target.value);
              }}
            />
          )}
        </Writes>
      </Field>
    </>
  );
}

export function AnswerPanel({
  answer,
  gateId,
  question,
  open,
  proposal,
  live,
  why,
}: {
  answer: AnswerGate;
  gateId: string;
  question: string;
  /** The gate still waits for its answer. */
  open: boolean;
  proposal: GateAnswer | undefined;
  /** Thinking: the proposal may change; false: up to date; undefined: the session ended. */
  live: boolean | undefined;
  /** Why the answer cannot be sent from here now: the agent waits for one itself. */
  why?: string | undefined;
}) {
  const form = useId();
  // the person's own once they edit it; until then the agent's latest
  const [edited, setEdited] = useState<GateAnswer | undefined>(undefined);
  const draft = edited ?? proposal ?? { decision: "approve", instructions: "" };
  const edit = (next: GateAnswer) => {
    setEdited(next);
  };
  const newer =
    edited !== undefined &&
    proposal !== undefined &&
    (proposal.decision !== draft.decision || proposal.instructions !== draft.instructions);
  const blocked = why !== undefined || !open || answer.isSuccess || noteTooLong(draft.instructions);
  return (
    <PlanPanel
      label="Answer"
      head={<Heading level="section">The gate's answer</Heading>}
      live={live}
    >
      <Asked text={question} />
      {!open || answer.isSuccess ? (
        <Callout role="status">
          This gate is answered: the run goes on, and this chat is over.
        </Callout>
      ) : (
        <form
          id={form}
          className="flex flex-col gap-3"
          onSubmit={(event) => {
            event.preventDefault();
            if (blocked) return;
            answer.mutate({ gateId, decision: draft.decision, note: draft.instructions.trim() });
          }}
        >
          {!proposal && (
            <p className="text-sm text-muted-foreground">
              The agent proposes an answer here once it has one. You can write your own.
            </p>
          )}
          <AnswerFields
            answer={draft}
            rows={8}
            onDecision={(decision) => {
              edit({ ...draft, decision });
            }}
            onInstructions={(instructions) => {
              edit({ ...draft, instructions });
            }}
          />
          <div className="flex flex-wrap gap-2">
            <WhyOff why={why}>
              <Button writes type="submit" size="sm" disabled={blocked} pending={answer.isPending}>
                <Icon name="send" />
                Send answer
              </Button>
            </WhyOff>
            {newer && (
              <Button
                type="button"
                size="sm"
                variant="secondary"
                onClick={() => {
                  setEdited(undefined);
                }}
              >
                <Icon name="ai" />
                Use the new proposal
              </Button>
            )}
          </div>
        </form>
      )}
    </PlanPanel>
  );
}
