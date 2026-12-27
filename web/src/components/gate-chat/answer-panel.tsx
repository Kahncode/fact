import type { ReactNode } from "react";

import { AnswerText } from "@/components/plan/answer-text";
import { PlanPanel } from "@/components/plan/plan-panel";
import type { StoredAnswer } from "@/components/plan/use-stored-answer";
import { Heading } from "@/components/ui/heading";
import type { GateAnswer } from "@/lib/gate-answer";
import { GATE_NOTE_MAX } from "@/lib/gate-note";

// A gate's chat's panel (docs/spec/ui-chats.md, An answer), there once the agent proposes an answer: its text, as the
// run will get it, which the person may edit. The composer's main button sends it (`gate-buttons`); on a narrow window
// the panel has the button too (`foot`).

/** What the panel calls the text: a choice's is a note, giving up's a reason. */
function textNames(need: string | null | undefined, decision: GateAnswer["decision"]) {
  if (!need) return { heading: "Your note", label: "Note (optional)", named: false };
  const heading = decision === "reject" ? "Reason" : "Your answer";
  return { heading, label: heading, named: true };
}

export function AnswerPanel({
  need,
  decision,
  stored,
  editable,
  live,
  foot,
}: {
  need: string | null | undefined;
  decision: GateAnswer["decision"];
  stored: StoredAnswer;
  /** The gate still waits, and nothing was sent. */
  editable: boolean;
  /** Thinking: the proposal may change; false: up to date; undefined: the session ended. */
  live: boolean | undefined;
  foot?: ReactNode;
}) {
  const names = textNames(need, decision);
  return (
    <PlanPanel
      label="Answer"
      head={<Heading level="section">{names.heading}</Heading>}
      live={live}
      foot={foot}
    >
      <AnswerText
        stored={stored}
        max={GATE_NOTE_MAX}
        editable={editable}
        label={names.label}
        hideLabel={names.named}
      />
    </PlanPanel>
  );
}
