import type { ReactNode } from "react";

import { MoreActions } from "@/components/header-actions";
import { Icon } from "@/components/icons";
import { AttachButton } from "@/components/plan/attached-files";
import { DictateButton, StopDictating } from "@/components/plan/dictation-buttons";
import { ModelPicker } from "@/components/plan/model-picker";
import type { Dictation } from "@/components/plan/use-dictation";
import { Button } from "@/components/ui/button";
import { useAllowed } from "@/lib/access";
import { currentChoice, type ModelPick } from "@/lib/model-choice";
import { useNarrow, useNarrowChat } from "@/lib/narrow";
import { cn } from "@/lib/utils";

// The composer's one bar of actions (docs/spec/ui-chats.md, The composer). From `lg`: `⋯` (Allow all actions, Pause, End chat,
// then Discard), the model picker, Attach files and Dictate at its left, then Send and the commit at its right. On a narrow
// window Attach files, Dictate, the session's main action and Send, its icon alone, stay in view, and the others are in
// the `⋯` sheet, Discard last; the chat's model is there alone (Change model). A choice's two buttons take a row under
// the bar.

export interface ComposerActions {
  /** Allow all actions, in a chat whose agent may act in fact. */
  allow?: ReactNode;
  discard?: ReactNode;
  pause?: ReactNode;
  /** End chat, while the chat has nothing to write or send. */
  end?: ReactNode;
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
  /** While it listens, the time takes Dictate's place and Stop takes Send's. */
  dictation: Dictation;
  /** The composer is off: nothing is attached or dictated. */
  disabled: boolean;
}

function NarrowBar({
  allow,
  discard,
  pause,
  end,
  model,
  beside,
  after,
  sendable,
  sending,
  sendPrimary,
  onAttach,
  dictation,
  disabled,
}: ComposerActions & SendState) {
  const { banner, hint } = useAllowed();
  const thumb = useNarrow(); // a thumb's 44 px, or the popup's 36 px
  const more = [allow, discard, pause, end].some(Boolean) || Boolean(model && currentChoice(model));
  return (
    <>
      <div
        className={cn(
          "flex flex-wrap items-center gap-1",
          thumb ? "[&_button]:h-11" : "[&_button]:h-9",
        )}
      >
        {more && (
          <MoreActions align="start" side="top">
            {allow}
            {pause}
            {model && <ModelPicker {...model} />}
            {end}
            {discard}
          </MoreActions>
        )}
        <AttachButton onAttach={onAttach} disabled={disabled} />
        <DictateButton dictation={dictation} disabled={disabled} />
        <span className="flex-1" />
        {beside}
        {after}
        {dictation.listening ? (
          <StopDictating key="stop" dictation={dictation} narrow />
        ) : (
          <Button
            key="send"
            writes
            type="submit"
            size="icon"
            aria-label="Send"
            variant={sendPrimary ? "default" : "secondary"}
            className={cn("ml-auto", thumb ? "w-11" : "w-9")}
            disabled={!sendable}
            pending={sending}
          >
            {!sending && <Icon name="send" />}
          </Button>
        )}
      </div>
      {/* the buttons' tooltip, which a tap does not open */}
      {banner && <p className="text-xs text-muted-foreground">{hint}</p>}
    </>
  );
}

export function ComposerBar(props: ComposerActions & SendState) {
  const narrow = useNarrowChat();
  if (narrow) return <NarrowBar {...props} />;
  const { allow, discard, pause, end, model, beside, after, sendable, sending, sendPrimary } =
    props;
  return (
    <div className="flex flex-wrap items-center gap-2">
      {[allow, discard, pause, end].some(Boolean) && (
        <MoreActions align="start" side="top">
          {allow}
          {pause}
          {end}
          {discard}
        </MoreActions>
      )}
      {model && <ModelPicker {...model} />}
      <AttachButton onAttach={props.onAttach} disabled={props.disabled} />
      <DictateButton dictation={props.dictation} disabled={props.disabled} />
      <span className="flex-1" />
      {beside}
      {props.dictation.listening ? (
        // keyed apart: one button reused would turn into Send within the click, and submit
        <StopDictating key="stop" dictation={props.dictation} narrow={false} />
      ) : (
        <Button
          key="send"
          writes
          type="submit"
          variant={sendPrimary ? "default" : "secondary"}
          disabled={!sendable}
          pending={sending}
        >
          <Icon name="send" />
          Send
        </Button>
      )}
      {after}
    </div>
  );
}
