import { useId, useState } from "react";

import { useAnswerGate } from "@/api/run-actions";
import { Icon } from "@/components/icons";
import { NeedsYouCard } from "@/components/needs-you/card";
import { LinkifiedText } from "@/components/linkified-text";
import { Writes } from "@/components/read-only";
import { Button } from "@/components/ui/button";
import { Kbd } from "@/components/ui/chip";
import { Field } from "@/components/ui/input";
import { GATE_NOTE_MAX, noteTooLong } from "@/lib/gate-note";
import { Textarea } from "@/components/ui/textarea";

// A gate's card: its question, a reply, then Approve or Reject. The inbox drives it (its `a`/`x` shortcuts and its own
// answer); everywhere else it answers the gate itself.

export type Decision = "approve" | "reject";

export interface GateControls {
  note: string;
  onNote: (note: string) => void;
  onDecide: (decision: Decision) => void;
  /** The decision being sent, until it settles; none while nothing is. */
  answering: Decision | undefined;
  error?: string | undefined;
  /** Show the inbox's keys on the buttons. */
  shortcuts?: boolean;
}

export function GateCard({ question, controls }: { question: string; controls: GateControls }) {
  const { note, onNote, onDecide, answering, error, shortcuts = false } = controls;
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
      {question && (
        <p className="reading wrap-anywhere whitespace-pre-wrap">
          <LinkifiedText text={question} />
        </p>
      )}
      <Field label="Your answer" limit={{ value: note, max: GATE_NOTE_MAX }}>
        <Writes className="flex w-full flex-col">
          {(readOnly) => (
            <Textarea
              value={note}
              disabled={readOnly}
              onChange={(event) => {
                onNote(event.target.value);
              }}
              rows={3}
              placeholder="Your answer, or why you reject it"
            />
          )}
        </Writes>
      </Field>
    </form>
  );
  return (
    <NeedsYouCard reason="The agent has a question." body={body} error={error}>
      <Button
        writes
        type="submit"
        form={form}
        size="sm"
        disabled={blocked}
        pending={answering === "approve"}
      >
        <Icon name="approve" />
        Approve {shortcuts && <Kbd>a</Kbd>}
      </Button>
      <Button
        writes
        type="button"
        size="sm"
        variant="secondary"
        disabled={blocked}
        pending={answering === "reject"}
        onClick={() => {
          onDecide("reject");
        }}
      >
        <Icon name="reject" />
        Reject {shortcuts && <Kbd>x</Kbd>}
      </Button>
    </NeedsYouCard>
  );
}

/** A gate answered from where it shows: the run's page, its step's panel, its task's page. */
export function OwnGate({
  runId,
  gateId,
  question,
}: {
  runId: string;
  gateId: string;
  question: string;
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
  return <GateCard question={question} controls={controls} />;
}
