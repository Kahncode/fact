import { useId, type ReactNode } from "react";

import { Icon } from "@/components/icons";
import { NeedsYouCard } from "@/components/needs-you/card";
import {
  Asked,
  NoteField,
  type Decision,
  type GateControls,
} from "@/components/needs-you/gate-fields";
import { Button } from "@/components/ui/button";
import { Kbd } from "@/components/ui/chip";
import { choiceWords, type ChoiceLabels } from "@/lib/answer-words";
import { noteTooLong } from "@/lib/gate-note";

/** A gate that is a choice (a project's own): its two buttons, with an optional note. */
export function DecisionCard({
  question,
  labels,
  controls,
  chat,
}: {
  question: string;
  labels: ChoiceLabels | undefined;
  controls: GateControls;
  /** Chat, the card's last action. */
  chat?: ReactNode;
}) {
  const { note, onDecide, answering, error, shortcuts = false } = controls;
  const form = useId();
  const words = choiceWords(labels);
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
        label="Note (optional)"
        placeholder="Why, or what the run should know"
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
    <NeedsYouCard reason="Choose how the run goes on." body={body} error={error} chat={chat}>
      {decision(
        "approve",
        <>
          <Icon name={words.approve.icon} />
          {words.approve.label} {shortcuts && <Kbd>a</Kbd>}
        </>,
      )}
      {decision(
        "reject",
        <>
          <Icon name={words.reject.icon} />
          {words.reject.label} {shortcuts && <Kbd>x</Kbd>}
        </>,
      )}
    </NeedsYouCard>
  );
}
