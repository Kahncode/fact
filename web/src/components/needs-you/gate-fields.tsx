import type { ReactNode } from "react";

import { Markdown } from "@/components/markdown";
import { Writes } from "@/components/read-only";
import { Field } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { GATE_NOTE_MAX } from "@/lib/gate-note";

// What every gate's card is made of (`gate.tsx`, `gate-choice.tsx`): what is asked, the note, and what answers it.

export type Decision = "approve" | "reject";
export interface GateControls {
  note: string;
  onNote: (note: string) => void;
  /** Send the decision with the note, or with `answer` in its place: the option picked. */
  onDecide: (decision: Decision, answer?: string) => void;
  /** The decision being sent, until it settles; none while nothing is. */
  answering: Decision | undefined;
  error?: Error | null | undefined;
  /** The confirmation an answer asks for while the gate's chat holds a plan (`usePlanConfirm`). */
  confirm?: ReactNode;
  /** Show the inbox's keys on the buttons. */
  shortcuts?: boolean;
  /** Whether Stop's form is open (the inbox's `x` opens it), with its setter; the card keeps its own without them. */
  stopping?: boolean | undefined;
  onStopping?: ((open: boolean) => void) | undefined;
}

export function NoteField({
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

/** The question, the steps or the gate's summary, as the agent wrote it, formatted. */
export function Asked({ text }: { text: string }) {
  return text ? (
    // a line break of plain text stays one
    <Markdown
      text={text}
      className="wrap-anywhere [&_li]:whitespace-pre-line [&_p]:whitespace-pre-line"
    />
  ) : null;
}
