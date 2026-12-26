import { useContext, useState, type ReactNode } from "react";

import { useDiscardEdit } from "@/api/edit-queries";
import { useDiscardDraft } from "@/api/planning-queries";
import { useDiscardResultsChat } from "@/api/results-chat-queries";
import { OutsideSheet } from "@/components/header-actions";
import { Icon } from "@/components/icons";
import { ActionError } from "@/components/ui/action-error";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Tooltip, TooltipTarget } from "@/components/ui/tooltip";
import { useReadOnly } from "@/lib/access";
import { SheetRowsContext, useNarrow } from "@/lib/narrow";
import { useSessionCopy, useSessionVariant } from "@/lib/session-variant";

// The session page's actions beside Send (docs/spec/planning-sessions.md, Drafts; docs/spec/ui-chats.md, AI edit):
// Discard, which asks to confirm, Pause, and the commit (planning's Commit plan, AI edit's Open PR), disabled with a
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
export const DISCARD_DELETES =
  "The session's work branch and its proposal are deleted, and the planning run ends if it is open. This cannot be undone.";

/**
 * Discard (Discard draft once the run ended): it asks to confirm (`ConfirmDialog`), then deletes the task's draft (on
 * AI edit's page, the project's edit draft). The only action that confirms (docs/design/patterns.md, Destructive
 * actions).
 */
export function DiscardButton({
  project,
  taskKey,
  label = "Discard",
  size,
  disabled = false,
  why,
  onDiscarded,
}: {
  project: string;
  taskKey: string;
  label?: string;
  size?: "sm";
  disabled?: boolean;
  why?: string | undefined;
  onDiscarded?: () => void;
}) {
  const copy = useSessionCopy();
  const variant = useSessionVariant();
  const edit = variant === "edit";
  const results = variant === "results" || variant === "results_change";
  const draft = useDiscardDraft(project);
  const editDraft = useDiscardEdit(project);
  const resultsDraft = useDiscardResultsChat(project);
  const discard = edit ? editDraft : results ? resultsDraft : draft;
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
          stays={copy.discardStays}
          action="Discard draft"
          pending={discard.isPending}
          onCancel={() => {
            setConfirming(false);
          }}
          onConfirm={() => {
            const done = {
              onSuccess: () => {
                setConfirming(false);
                onDiscarded?.();
              },
            };
            if (edit) editDraft.mutate(undefined, done);
            else if (results) resultsDraft.mutate(taskKey, done);
            else draft.mutate(taskKey, done);
          }}
        />
      )}
      <OutsideSheet>
        <ActionError error={discard.error} what="discard" className="basis-full" />
      </OutsideSheet>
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

/** The session's commit: Commit plan or Open PR, by the page's variant (or `label`: Update task), at once. */
export function CommitButton({
  why,
  count,
  label,
  pending = false,
  onCommit,
}: {
  /** Its words when the variant's do not fit: Update task, for a plan that only updates the chat's own task. */
  label?: string | undefined;
  /** Why it is off; undefined when the session may commit and waits. */
  why: string | undefined;
  /** `1 + 3`: the spec files and the tasks it writes. */
  count: string | undefined;
  pending?: boolean;
  onCommit: () => void;
}) {
  const copy = useSessionCopy();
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
        <Icon name={copy.commitIcon} />
        {label ?? copy.commit}
        {/* a flex container drops the space from the layout; it keeps the accessible name apart */}
        {!why && count && " "}
        {!why && count && <span className="font-mono">{count}</span>}
      </Button>
    </WhyOff>
  );
}
