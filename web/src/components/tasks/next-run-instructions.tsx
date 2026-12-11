import type { KeyboardEvent } from "react";

import { Writes } from "@/components/read-only";
import { Field } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { INSTRUCTIONS_MAX_CHARS, tooLong } from "@/lib/next-run-instructions";

// Instructions for the next run (docs/spec/05-domain-model.md, Instructions): what a person did, found or wants, given
// on Done, Reschedule (the held card) and Run now. Every agent session of the task's next run gets them, then no later
// run. Optional: left empty, the action does what it did without it.

export function NextRunInstructions({
  value,
  onChange,
  onEnter,
  autoFocus = false,
  label = "Instructions for the next run (optional)",
}: {
  value: string;
  onChange: (value: string) => void;
  /** Enter submits (Shift+Enter is a new line), so an action with no text stays one key away. */
  onEnter?: () => void;
  autoFocus?: boolean;
  /** The field's label: the held card's "Instructions (optional)" beside Done and Reschedule. */
  label?: string;
}) {
  const keyDown = (event: KeyboardEvent<HTMLTextAreaElement>) => {
    if (!onEnter || event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing)
      return;
    event.preventDefault();
    onEnter();
  };
  return (
    <Field
      label={label}
      error={
        tooLong(value)
          ? `Too long: ${INSTRUCTIONS_MAX_CHARS.toLocaleString("en-US")} characters at most, this has ${value.length.toLocaleString("en-US")}.`
          : undefined
      }
    >
      <Writes className="flex w-full flex-col">
        {(readOnly) => (
          <Textarea
            value={value}
            disabled={readOnly}
            autoFocus={autoFocus}
            rows={2}
            placeholder="What you did or found, and what the agent should do next."
            onChange={(event) => {
              onChange(event.target.value);
            }}
            onKeyDown={keyDown}
          />
        )}
      </Writes>
    </Field>
  );
}
