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
import { noteTooLong } from "@/lib/gate-note";

/** The names a gate's workflow gave its two buttons; none: Approve and Decline. */
export interface ChoiceLabels {
  approve_label?: string | null | undefined;
  decline_label?: string | null | undefined;
}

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
    <NeedsYouCard reason="Choose how the run goes on." body={body} error={error}>
      {decision(
        "approve",
        <>
          <Icon name="approve" />
          {labels?.approve_label ?? "Approve"} {shortcuts && <Kbd>a</Kbd>}
        </>,
      )}
      {decision(
        "reject",
        <>
          <Icon name="decline" />
          {labels?.decline_label ?? "Decline"} {shortcuts && <Kbd>x</Kbd>}
        </>,
      )}
      {chat}
    </NeedsYouCard>
  );
}
