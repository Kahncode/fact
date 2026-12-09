import type { ReactNode, RefObject } from "react";

import { Icon } from "@/components/icons";
import { Writes } from "@/components/read-only";
import { Button } from "@/components/ui/button";
import { Kbd } from "@/components/ui/chip";
import { Textarea } from "@/components/ui/textarea";
import { useSessionCopy } from "@/lib/session-variant";

// The planning view's docked composer (docs/spec/11-ui-and-notifications.md, Planning view; DESIGN.md, Components:
// `Composer`): the guide callout saying where the session stands, the message field, and every action on one bar
// beside Send: what comes before it (Discard, Pause) at its left, what comes after it (Commit plan) at its right. Enter
// sends, Shift+Enter starts a new line.

export function Composer({
  guide,
  value,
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
  const send = () => {
    if (canSend && value.trim()) onSend(value);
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
      <Writes className="flex w-full flex-col">
        {(readOnly) => (
          <Textarea
            ref={fieldRef}
            aria-label="Message"
            rows={2}
            value={value}
            disabled={readOnly}
            placeholder={placeholder}
            className="resize-none"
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
          disabled={!canSend || !value.trim()}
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
