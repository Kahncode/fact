import type { Schemas } from "@/api/client";
import { gateAnswerTitle, gateButtons } from "@/components/gate-chat/gate-send";
import { AnswerText } from "@/components/plan/answer-text";
import type { StoredAnswer } from "@/components/plan/use-stored-answer";
import { Heading } from "@/components/ui/heading";
import type { GateAnswer } from "@/lib/gate-answer";
import { GATE_NOTE_MAX } from "@/lib/gate-note";

// The answer a chat proposes for its gate (docs/spec/ui-chats.md, An answer), as the run will get it, which the person
// may edit: alone in the panel, where the composer's main button sends it (`gate-buttons`), or above a plan's tabs,
// where the commit does.

interface Shown {
  gate: Schemas["GateChat"];
  decision: GateAnswer["decision"];
  stored: StoredAnswer;
  editable: boolean;
}

export function GateAnswerBody({ gate, decision, stored, editable }: Shown) {
  const named = Boolean(gate.human_need); // the heading names the field already
  return (
    <AnswerText
      stored={stored}
      max={GATE_NOTE_MAX}
      editable={editable}
      label={named ? gateAnswerTitle(gate.human_need, decision) : "Note (optional)"}
      hideLabel={named}
    />
  );
}

/** The gate's answer that goes with a plan; a choice says which of its two the commit sends. */
export function GateAnswerSection({ gate, decision, stored, editable }: Shown) {
  const choice = gate.human_need ? undefined : gateButtons(null, gate, decision).at(-1);
  return (
    <section aria-label="Answer" className="flex flex-col gap-3">
      <Heading level="section">Your answer</Heading>
      <AnswerText
        stored={stored}
        max={GATE_NOTE_MAX}
        editable={editable}
        label="Your answer"
        hideLabel
        rows={4}
      />
      {choice && (
        <p className="text-xs text-muted-foreground">Committing sends it as {choice.label}.</p>
      )}
    </section>
  );
}
