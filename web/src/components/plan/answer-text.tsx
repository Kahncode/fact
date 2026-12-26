import { useRef, useState } from "react";

import { Icon } from "@/components/icons";
import { Markdown } from "@/components/markdown";
import { Writes } from "@/components/read-only";
import type { StoredAnswer } from "@/components/plan/use-stored-answer";
import { ActionError } from "@/components/ui/action-error";
import { Button } from "@/components/ui/button";
import { Field } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";

// The answer a chat proposes, as the run will get it (docs/spec/ui-chats.md, An answer): formatted text, with Edit,
// which turns it into a field; Use the agent's version goes back to the agent's. The button that sends it is the
// composer's.

export function AnswerText({
  stored,
  max,
  editable,
  label,
  hideLabel = false,
  rows = 9,
}: {
  stored: StoredAnswer;
  /** The API's longest text. */
  max: number;
  editable: boolean;
  /** The field's name. */
  label: string;
  /** The heading above names the field already. */
  hideLabel?: boolean;
  rows?: number;
}) {
  const [editing, setEditing] = useState(false);
  const field = editing && editable;
  // only Edit focuses the field: it also comes back once the agent replies, while the person may be in the composer
  const focus = useRef(false);
  const useAgent = editable && (field || stored.edited) && (
    <Button
      writes
      type="button"
      size="sm"
      variant="secondary"
      // the field keeps the focus: losing it would store the text being dropped
      onMouseDown={(event) => {
        event.preventDefault();
      }}
      onClick={() => {
        stored.useAgent();
        setEditing(false);
      }}
    >
      <Icon name="ai" />
      Use the agent&apos;s version
    </Button>
  );
  return (
    <div className="flex flex-col gap-3">
      {field ? (
        <Field label={label} hideLabel={hideLabel} limit={{ value: stored.instructions, max }}>
          <Writes className="flex w-full flex-col">
            {(readOnly) => (
              <Textarea
                ref={(node) => {
                  if (node && focus.current) {
                    focus.current = false;
                    node.focus();
                  }
                }}
                value={stored.instructions}
                disabled={readOnly}
                rows={rows}
                onChange={(event) => {
                  stored.setInstructions(event.target.value);
                }}
                onBlur={stored.store}
              />
            )}
          </Writes>
        </Field>
      ) : (
        <Markdown text={stored.instructions} className="wrap-anywhere [&_p]:whitespace-pre-wrap" />
      )}
      {editable && (
        <div className="flex flex-wrap gap-2">
          {!field && (
            <Button
              writes
              type="button"
              size="sm"
              variant="secondary"
              onClick={() => {
                focus.current = true;
                setEditing(true);
              }}
            >
              <Icon name="edit" />
              Edit
            </Button>
          )}
          {useAgent}
        </div>
      )}
      <ActionError error={stored.storeError} what="store the edit" />
    </div>
  );
}
