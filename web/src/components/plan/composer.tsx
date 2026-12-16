import { useState, type ReactNode, type RefObject } from "react";

import { Icon } from "@/components/icons";
import { Writes } from "@/components/read-only";
import { Button } from "@/components/ui/button";
import { Kbd } from "@/components/ui/chip";
import { HeightHandle } from "@/components/ui/height-handle";
import { Field } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { useReadOnly } from "@/lib/access";
import { overLimit } from "@/lib/limits";
import { cn } from "@/lib/utils";
import { useSessionCopy } from "@/lib/session-variant";

// The planning view's docked composer (docs/spec/11-ui-and-notifications.md, Planning view; DESIGN.md, Components:
// `Composer`): the guide callout saying where the session stands, the message field, and every action on one bar
// beside Send: what comes before it (Discard, Pause) at its left, what comes after it (Commit plan) at its right. Enter
// sends, Shift+Enter starts a new line. The field grows with its text up to 40% of the window, then scrolls. Docked at
// the bottom, it is resized from its top edge and top right corner (`HeightHandle`), up to 45% of the window, so the bar under it stays in view.

const MIN_PX = 60; // two rows
const MAX_SHARE = 0.45;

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
  const readOnlyPage = useReadOnly();
  const [height, setHeight] = useState<number>(); // the dragged one; its text's own until then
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
      <div className="relative">
        <Field label="Message" hideLabel limit={{ value, max }}>
          <Writes className="flex w-full flex-col">
            {(readOnly) => (
              <Textarea
                ref={fieldRef}
                rows={2}
                value={value}
                disabled={readOnly}
                placeholder={placeholder}
                style={height === undefined ? undefined : { height }}
                className={cn(
                  "min-h-[3.75rem] resize-none",
                  height === undefined ? "field-sizing-content max-h-[40vh]" : "max-h-[45vh]",
                )}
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
        {/* outside the field's label, which would take its name for the message's */}
        {!readOnlyPage && (
          <HeightHandle
            name="message"
            min={MIN_PX}
            max={window.innerHeight * MAX_SHARE}
            onResize={setHeight}
          />
        )}
      </div>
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
