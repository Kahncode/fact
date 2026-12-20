import { useState, type ReactNode, type RefObject } from "react";

import { useChatCommands } from "@/api/command-queries";
import { Icon } from "@/components/icons";
import { CommandMenu } from "@/components/plan/command-menu";
import { useCommandMenu } from "@/components/plan/use-command-menu";
import { Writes } from "@/components/read-only";
import { Button } from "@/components/ui/button";
import { HeightHandle } from "@/components/ui/height-handle";
import { Field } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";
import { useReadOnly } from "@/lib/access";
import { overLimit } from "@/lib/limits";
import { cn } from "@/lib/utils";
import { useSessionCopy } from "@/lib/session-variant";

// The planning view's docked composer (docs/spec/ui-chats.md, The composer; DESIGN.md, Components: `Composer`): what
// the person can do now, the message field and every action on one bar beside Send: what comes before it (Discard,
// Pause) at its left, what comes after it (Commit plan) at its right. Nothing sits above it; an error that stops a
// message shows under the bar. While an action runs, the field and Send are off (`disabled`). Enter sends,
// Shift+Enter starts a new line, which no hint says. The field grows with its text up to 40% of the window, then scrolls. Docked at
// the bottom, it is resized from its top edge and top right corner (`HeightHandle`), up to 45% of the window, so the bar under it stays in view.
// In a planning chat, `/` at the start of the message opens the menu of the repository's commands above the field
// (`CommandMenu`), with the keyboard of `useCommandMenu`.

const MIN_PX = 60; // two rows
const MAX_SHARE = 0.45;

export function Composer({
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
  beside,
  after,
  fieldRef,
  project,
  disabled = false,
}: {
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
  /** Why the last message was not sent, or what the composer says of it (it replaced the one queued). */
  error?: ReactNode;
  before?: ReactNode;
  /** Right before Send: a committed plan's New chat. */
  beside?: ReactNode;
  after?: ReactNode;
  fieldRef?: RefObject<HTMLTextAreaElement | null>;
  /** The chat's project: its home repository's commands make the menu (a planning chat's alone). */
  project?: string;
  /** An action runs: the field and Send are off until it ends. */
  disabled?: boolean;
}) {
  const copy = useSessionCopy();
  const readOnlyPage = useReadOnly();
  const [height, setHeight] = useState<number>(); // the dragged one; its text's own until then
  const menu = useCommandMenu(useChatCommands(project), value, onChange);
  const sendable = canSend && !disabled && Boolean(value.trim()) && !overLimit(value, max);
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
      <div className="relative">
        <Field label="Message" hideLabel limit={{ value, max }}>
          <Writes className="flex w-full flex-col">
            {(readOnly) => (
              <Textarea
                ref={fieldRef}
                rows={2}
                aria-autocomplete={menu.open ? "list" : undefined}
                aria-expanded={menu.open || undefined}
                aria-controls={menu.open ? menu.id : undefined}
                aria-activedescendant={menu.open ? `${menu.id}-${String(menu.active)}` : undefined}
                value={value}
                disabled={readOnly || disabled}
                placeholder={placeholder}
                style={height === undefined ? undefined : { height }}
                className={cn(
                  "min-h-[3.75rem] resize-none",
                  height === undefined ? "field-sizing-content max-h-[40vh]" : "max-h-[45vh]",
                )}
                onChange={(event) => {
                  menu.onChange(event.target.value);
                  onChange(event.target.value);
                }}
                onKeyDown={(event) => {
                  if (menu.onKeyDown(event)) return;
                  if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                    event.preventDefault();
                    send();
                  }
                }}
              />
            )}
          </Writes>
        </Field>
        {menu.open && (
          <CommandMenu
            id={menu.id}
            commands={menu.options}
            active={menu.active}
            onHover={menu.setActive}
            onChoose={menu.choose}
          />
        )}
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
        <span className="flex-1" />
        {beside}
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
