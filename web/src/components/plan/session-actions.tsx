import { useContext, useState, type ReactNode } from "react";

import { useDiscardDraft } from "@/api/planning-queries";
import { OutsideSheet } from "@/components/header-actions";
import { Icon } from "@/components/icons";
import { ActionError } from "@/components/ui/action-error";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Tooltip, TooltipTarget } from "@/components/ui/tooltip";
import { useReadOnly } from "@/lib/access";
import type { ChatCommit } from "@/lib/chat-commit";
import { SheetRowsContext, useNarrow } from "@/lib/narrow";

// A chat's actions beside Send (docs/spec/planning-sessions.md, Drafts; docs/spec/ui-chats.md, The composer): Discard,
// which asks to confirm, End chat, which does not, Pause, and the commit, in the words of what it writes (`lib/chat-commit`), disabled with a
// tooltip saying why until the session may commit. Each has its icon.

/**
 * A button that is off for a reason: its tooltip says it (a `read` viewer gets the read-only one from `writes`). With no
 * hover on a phone, a tap on the button opens the tooltip on a narrow window, and a row of the `⋯` sheet says it under.
 */
export function WhyOff({ why, children }: { why: string | undefined; children: ReactNode }) {
  const readOnly = useReadOnly();
  const narrow = useNarrow();
  const inSheet = useContext(SheetRowsContext);
  if (!why || readOnly) return <>{children}</>;
  if (inSheet)
    return (
      <div>
        {children}
        <p className="pr-3 pb-2 pl-10 text-xs text-ink-muted">{why}</p>
      </div>
    );
  return (
    <Tooltip content={why} opensOnTap={narrow}>
      <TooltipTarget>{children}</TooltipTarget>
    </Tooltip>
  );
}

/** What Discard deletes and what stays, the same wherever it is offered. */
const DISCARD_DELETES =
  "The session's work branch and proposal are deleted, and the run ends if it is open. This cannot be undone.";
const DISCARD_STAYS = "The conversation and the runs stay, as history.";

/** The request that discards a chat's draft, whichever chat it is; `onDone` once it is discarded. */
export interface DiscardAction {
  go: (onDone: () => void) => void;
  isPending: boolean;
  error: Error | null;
}

/**
 * Discard (Discard draft once the run ended): it asks to confirm (`ConfirmDialog`), then deletes the chat's
 * draft. The only action that confirms (docs/design/patterns.md, Destructive
 * actions).
 */
export function DiscardButton({
  discard,
  label = "Discard",
  size,
  disabled = false,
  why,
}: {
  discard: DiscardAction;
  label?: string;
  size?: "sm";
  disabled?: boolean;
  why?: string | undefined;
}) {
  const [confirming, setConfirming] = useState(false);
  const inSheet = useContext(SheetRowsContext); // there the destructive row stands apart, in its colour
  return (
    <>
      <WhyOff why={disabled ? why : undefined}>
        <Button
          writes
          type="button"
          variant={inSheet ? "destructive" : "secondary"}
          size={size}
          disabled={disabled}
          pending={discard.isPending}
          onClick={() => {
            setConfirming(true);
          }}
        >
          <Icon name="delete" />
          {label}
        </Button>
      </WhyOff>
      {confirming && (
        <ConfirmDialog
          question="Discard this draft?"
          deletes={DISCARD_DELETES}
          stays={DISCARD_STAYS}
          action="Discard draft"
          pending={discard.isPending}
          onCancel={() => {
            setConfirming(false);
          }}
          onConfirm={() => {
            discard.go(() => {
              setConfirming(false);
            });
          }}
        />
      )}
      <OutsideSheet>
        <ActionError error={discard.error} what="discard" className="basis-full" />
      </OutsideSheet>
    </>
  );
}

/** Discard of the draft of a task's chat, outside the chat's page: the task's page, its Needs you card. */
export function DiscardDraftButton({
  project,
  taskKey,
  ...button
}: {
  project: string;
  taskKey: string;
  label: string;
  size?: "sm";
}) {
  const draft = useDiscardDraft(project);
  return (
    <DiscardButton
      {...button}
      discard={{
        go: (onDone) => {
          draft.mutate(taskKey, { onSuccess: onDone });
        },
        isPending: draft.isPending,
        error: draft.error,
      }}
    />
  );
}

/** The request that ends a chat which has nothing to write or send. */
export interface EndAction {
  go: () => void;
  isPending: boolean;
  error: Error | null;
}

/** End chat, at once: a row of `⋯`, and the main button (`main`) when the agent offers it. The row alone says a failure. */
export function EndChatButton({
  end,
  why,
  main = false,
}: {
  end: EndAction;
  why: string | undefined;
  main?: boolean;
}) {
  return (
    <>
      <WhyOff why={why}>
        <Button
          writes
          type="button"
          variant={main && !why ? "default" : "secondary"}
          disabled={why !== undefined}
          pending={end.isPending}
          onClick={end.go}
        >
          <Icon name="done" />
          End chat
        </Button>
      </WhyOff>
      {!main && (
        <OutsideSheet>
          <ActionError error={end.error} what="end the chat" className="basis-full" />
        </OutsideSheet>
      )}
    </>
  );
}

export function PauseButton({
  disabled,
  why,
  pending,
  onPause,
}: {
  disabled: boolean;
  why?: string | undefined;
  pending: boolean;
  onPause: () => void;
}) {
  return (
    <WhyOff why={disabled ? why : undefined}>
      <Button
        writes
        type="button"
        variant="secondary"
        disabled={disabled}
        pending={pending}
        onClick={onPause}
      >
        <Icon name="held" />
        Pause
      </Button>
    </WhyOff>
  );
}

/** The chat's commit, named after what it writes, at once; on a phone a label that says + PR has no icon. */
export function CommitButton({
  commit: { label, icon, withPr, why },
  pending = false,
  onCommit,
}: {
  commit: ChatCommit;
  pending?: boolean;
  onCommit: () => void;
}) {
  const narrow = useNarrow();
  return (
    <WhyOff why={why}>
      <Button
        writes
        type="button"
        variant={why ? "secondary" : "default"}
        disabled={why !== undefined}
        pending={pending}
        onClick={onCommit}
      >
        {!(narrow && withPr) && <Icon name={icon} />}
        {label}
      </Button>
    </WhyOff>
  );
}
