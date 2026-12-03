import { useState, type ReactNode } from "react";

import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Tooltip, TooltipTarget } from "@/components/ui/tooltip";
import { useReadOnly } from "@/lib/access";

// The planning view's actions beside Send (docs/spec/08-planning.md, Pause, abandon and continue): Abandon, which asks
// to confirm, Pause, and Commit plan, disabled with a tooltip saying why until the planner says its plan is complete.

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

export function AbandonButton({
  disabled,
  why,
  pending,
  onAbandon,
}: {
  disabled: boolean;
  why?: string | undefined;
  pending: boolean;
  onAbandon: () => void;
}) {
  const [confirming, setConfirming] = useState(false);
  return (
    <>
      <WhyOff why={disabled ? why : undefined}>
        <Button
          writes
          variant="secondary"
          disabled={disabled}
          pending={pending}
          onClick={() => {
            setConfirming(true);
          }}
        >
          Abandon
        </Button>
      </WhyOff>
      {confirming && (
        <Dialog
          title="Abandon this session?"
          onClose={() => {
            setConfirming(false);
          }}
        >
          <p className="text-sm">
            The session ends and writes nothing. Its conversation and proposal are kept: Continue
            picks it up where it stopped.
          </p>
          <div className="flex justify-end gap-2">
            <Button
              variant="secondary"
              onClick={() => {
                setConfirming(false);
              }}
            >
              Keep planning
            </Button>
            <Button
              writes
              variant="destructive"
              pending={pending}
              onClick={() => {
                onAbandon();
                setConfirming(false);
              }}
            >
              Abandon session
            </Button>
          </div>
        </Dialog>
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
        Commit plan
        {/* a flex container drops the space from the layout; it keeps the accessible name apart */}
        {!why && count && " "}
        {!why && count && <span className="font-mono">{count}</span>}
      </Button>
    </WhyOff>
  );
}
