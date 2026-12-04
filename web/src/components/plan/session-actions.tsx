import { useState, type ReactNode } from "react";

import { useDiscardDraft } from "@/api/planning-queries";
import { Icon } from "@/components/icons";
import { Button } from "@/components/ui/button";
import { ConfirmDialog } from "@/components/ui/confirm-dialog";
import { Tooltip, TooltipTarget } from "@/components/ui/tooltip";
import { useReadOnly } from "@/lib/access";

// The planning view's actions beside Send (docs/spec/08-planning.md, Drafts): Discard, which asks to confirm, Pause,
// and Commit plan, disabled with a tooltip saying why until the planner says its plan is complete. Each has its icon.

/** A button that is off for a reason: its tooltip says it (a `read` viewer gets the read-only one from `writes`). */
export function WhyOff({ why, children }: { why: string | undefined; children: ReactNode }) {
  const readOnly = useReadOnly();
  if (!why || readOnly) return <>{children}</>;
  return (
    <Tooltip content={why}>
      <TooltipTarget>{children}</TooltipTarget>
    </Tooltip>
  );
}

/** What Discard deletes and what stays, the same wherever it is offered. */
export const DISCARD_DELETES =
  "The session's work branch and its proposal are deleted, and the planning run ends if it is open. This cannot be undone.";
export const DISCARD_STAYS =
  "The conversation and the runs stay, as history. Plan on the task starts a new session afresh.";

/**
 * Discard (Discard draft once the run ended): it asks to confirm (`ConfirmDialog`), then deletes the task's draft.
 * The only action that confirms (docs/web/design/DESIGN.md, Destructive actions).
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
  const discard = useDiscardDraft(project);
  const [confirming, setConfirming] = useState(false);
  return (
    <>
      <WhyOff why={disabled ? why : undefined}>
        <Button
          writes
          variant="secondary"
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
            discard.mutate(taskKey, {
              onSuccess: () => {
                setConfirming(false);
                onDiscarded?.();
              },
            });
          }}
        />
      )}
      {discard.error && (
        <p role="alert" className="basis-full text-sm text-status-failed">
          Could not discard: {discard.error.message}
        </p>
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
      <Button writes variant="secondary" disabled={disabled} pending={pending} onClick={onPause}>
        <Icon name="held" />
        Pause
      </Button>
    </WhyOff>
  );
}

export function CommitButton({
  why,
  count,
  onOpen,
}: {
  /** Why it is off; undefined when the plan is complete and the session waits. */
  why: string | undefined;
  /** `1 + 3`: the spec files and the tasks it writes. */
  count: string | undefined;
  onOpen: () => void;
}) {
  return (
    <WhyOff why={why}>
      <Button
        writes
        variant={why ? "secondary" : "default"}
        disabled={why !== undefined}
        onClick={onOpen}
      >
        <Icon name="done" />
        Commit plan
        {/* a flex container drops the space from the layout; it keeps the accessible name apart */}
        {!why && count && " "}
        {!why && count && <span className="font-mono">{count}</span>}
      </Button>
    </WhyOff>
  );
}
