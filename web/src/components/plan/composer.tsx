import type { ReactNode, RefObject } from "react";

import { Icon } from "@/components/icons";
import { Writes } from "@/components/read-only";
import { Button } from "@/components/ui/button";
import { Kbd } from "@/components/ui/chip";
import { Field } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { overLimit } from "@/lib/limits";
import { useSessionCopy } from "@/lib/session-variant";

// The planning view's docked composer (docs/spec/11-ui-and-notifications.md, Planning view; DESIGN.md, Components:
// `Composer`): the guide callout saying where the session stands, the message field, and every action on one bar
// beside Send: what comes before it (Discard, Pause) at its left, what comes after it (Commit plan) at its right. Enter
// sends, Shift+Enter starts a new line. The field grows with its text up to 40% of the window, then scrolls; its corner
// drags it, as every `Textarea`.

export function Composer({
  guide,
  value,
  max,
  onChange,
  onSend,
  canSend,
  sending,
  sendPrimary,
  placeholder,
  error,
  before,
  after,
  fieldRef,
}: {
  /** The callout above the field. */
  guide?: ReactNode;
  value: string;
  /** The API's longest message here (`LIMITS`): Send waits past it. */
  max: number;
  onChange: (text: string) => void;
  onSend: (text: string) => void;
  /** The session takes a message now (it waits for the person). */
  canSend: boolean;
  sending: boolean;
  /** Send is the bar's main action, unless the commit (Commit plan, Open PR) is. */
  sendPrimary: boolean;
  placeholder: string;
  error?: ReactNode;
  before?: ReactNode;
  after?: ReactNode;
  fieldRef?: RefObject<HTMLTextAreaElement | null>;
}) {
  const copy = useSessionCopy();
  const sendable = canSend && Boolean(value.trim()) && !overLimit(value, max);
  const send = () => {
    if (sendable) onSend(value);
  };
  return (
    <form
      aria-label={copy.composer}
      className="flex flex-col gap-2 border-t pt-3"
      onSubmit={(event) => {
        event.preventDefault();
        send();
      }}
    >
      {guide}
      <Field label="Message" hideLabel limit={{ value, max }}>
        <Writes className="flex w-full flex-col">
          {(readOnly) => (
            <Textarea
              ref={fieldRef}
              rows={2}
              value={value}
              disabled={readOnly}
              placeholder={placeholder}
              className="field-sizing-content max-h-[40vh] min-h-[3.75rem]"
              onChange={(event) => {
                onChange(event.target.value);
              }}
              onKeyDown={(event) => {
                if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                  event.preventDefault();
                  send();
                }
              }}
            />
          )}
        </Writes>
      </Field>
      <div className="flex flex-wrap items-center gap-2">
        {before}
        <span className="hidden flex-1 text-right text-xs text-muted-foreground sm:inline">
          <Kbd>Enter</Kbd> send · <Kbd>Shift</Kbd>+<Kbd>Enter</Kbd> new line
        </span>
        <span className="flex-1 sm:hidden" />
        <Button
          writes
          type="submit"
          variant={sendPrimary ? "default" : "secondary"}
          disabled={!sendable}
          pending={sending}
        >
          <Icon name="send" />
          Send
        </Button>
        {after}
      </div>
      {error}
    </form>
  );
}
