import { useId, useState } from "react";

import { useAnswerGate } from "@/api/run-actions";
import { Icon } from "@/components/icons";
import { NeedsYouCard } from "@/components/needs-you/card";
import { LinkifiedText } from "@/components/linkified-text";
import { Button } from "@/components/ui/button";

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
  const body = (
    <form
      id={form}
      className="flex flex-col gap-2"
      onSubmit={(event) => {
        event.preventDefault();
        onDecide("approve");
      }}
    >
      {question && (
        <p className="reading wrap-anywhere whitespace-pre-wrap">
          <LinkifiedText text={question} />
        </p>
      )}
      <label className="flex flex-col gap-1 font-medium">
        Reply
        <textarea
          value={note}
          onChange={(event) => {
            onNote(event.target.value);
          }}
          rows={3}
          placeholder="For the run, such as why you reject"
          className="rounded-md border bg-paper px-3 py-2 text-sm font-normal focus-visible:ring-[3px] focus-visible:ring-ring/50 focus-visible:outline-none"
        />
      </label>
    </form>
  );
  return (
    <NeedsYouCard reason="The agent has a question." body={body} error={error}>
      <Button
        type="submit"
        form={form}
        size="sm"
        disabled={answering !== undefined}
        pending={answering === "approve"}
      >
        <Icon name="approve" />
        Approve {shortcuts && <kbd className="text-xs opacity-70">a</kbd>}
      </Button>
      <Button
        type="button"
        size="sm"
        variant="secondary"
        disabled={answering !== undefined}
        pending={answering === "reject"}
        onClick={() => {
          onDecide("reject");
        }}
      >
        <Icon name="reject" />
        Reject {shortcuts && <kbd className="text-xs opacity-70">x</kbd>}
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
