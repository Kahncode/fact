import type { ReactNode } from "react";

import { MoreActions } from "@/components/header-actions";
import { Icon } from "@/components/icons";
import { AttachButton } from "@/components/plan/attached-files";
import { ModelPicker } from "@/components/plan/model-picker";
import { Button } from "@/components/ui/button";
import { useAllowed } from "@/lib/access";
import { currentChoice, type ModelPick } from "@/lib/model-choice";
import { useNarrow } from "@/lib/narrow";

// The composer's one bar of actions (docs/spec/ui-chats.md, The composer). From `lg`: `⋯` (Pause, then
// Discard), the model picker and Attach files at its left, then Send and the commit at its right. On a narrow window
// Attach files, the session's main action and Send, its icon alone, stay in view, and the others are in the `⋯` sheet,
// Discard last, the chat's model named beside them.

export interface ComposerActions {
  discard?: ReactNode;
  pause?: ReactNode;
  /** The model picker's choices and pick; none while an action runs, or in a chat that offers no choice. */
  model?: ModelPick | undefined;
  /** Right before the main actions: a committed plan's New chat. */
  beside?: ReactNode;
  /** The session's commit: Commit plan, Open PR, an answer. */
  after?: ReactNode;
}

interface SendState {
  sendable: boolean;
  sending: boolean;
  sendPrimary: boolean;
  onAttach: (files: File[]) => void;
  /** The composer is off: nothing is attached. */
  disabled: boolean;
}

function NarrowBar({
  discard,
  pause,
  model,
  beside,
  after,
  sendable,
  sending,
  sendPrimary,
  onAttach,
  disabled,
}: ComposerActions & SendState) {
  const { banner, hint } = useAllowed();
  const choice = model && currentChoice(model);
  const more = Boolean(discard) || Boolean(pause) || choice !== undefined;
  return (
    <>
      <div className="flex flex-wrap items-center gap-1 [&_button]:h-11">
        {more && (
          <MoreActions>
            {pause}
            {model && <ModelPicker {...model} />}
            {discard}
          </MoreActions>
        )}
        <AttachButton onAttach={onAttach} disabled={disabled} />
        <span className="min-w-0 flex-1 truncate text-xs text-ink-muted">{choice?.name}</span>
        {beside}
        {after}
        <Button
          writes
          type="submit"
          size="icon"
          aria-label="Send"
          variant={sendPrimary ? "default" : "secondary"}
          className="ml-auto w-11"
          disabled={!sendable}
          pending={sending}
        >
          {!sending && <Icon name="send" />}
        </Button>
      </div>
      {/* the buttons' tooltip, which a tap does not open */}
      {banner && <p className="text-xs text-muted-foreground">{hint}</p>}
    </>
  );
}

export function ComposerBar(props: ComposerActions & SendState) {
  const narrow = useNarrow();
  if (narrow) return <NarrowBar {...props} />;
  const { discard, pause, model, beside, after, sendable, sending, sendPrimary } = props;
  return (
    <div className="flex flex-wrap items-center gap-2">
      {Boolean(discard ?? pause) && (
        <MoreActions align="start" side="top">
          {pause}
          {discard}
        </MoreActions>
      )}
      {model && <ModelPicker {...model} />}
      <AttachButton onAttach={props.onAttach} disabled={props.disabled} />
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
  );
}
