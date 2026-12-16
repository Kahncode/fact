import { useState, type ReactNode } from "react";

import type { GateControls } from "@/components/needs-you/gate-fields";
import { StopForm } from "@/components/run/run-actions";

// A gate card's Stop: the run page's Stop form, opened by the button (or the inbox's `x`), and what it said once sent.

export interface GateStop {
  /** Whether Stop's form is open. */
  stopping: boolean;
  open: () => void;
  /** Stop's form while open, then what it said. */
  panel: ReactNode;
}

/** Stop's state: the inbox's (`controls.stopping`), else the card's own. */
export function useGateStop(runId: string | undefined, controls: GateControls): GateStop {
  const [ownStopping, setOwnStopping] = useState(false);
  const [notice, setNotice] = useState<string>();
  const stopping = controls.stopping ?? ownStopping;
  const setStopping = controls.onStopping ?? setOwnStopping;
  const panel = (
    <>
      {stopping && runId && (
        <StopForm
          runId={runId}
          onDone={(message) => {
            setStopping(false);
            setNotice(message);
          }}
        />
      )}
      {notice && (
        <p role="status" className="text-sm text-muted-foreground">
          {notice}
        </p>
      )}
    </>
  );
  return {
    stopping,
    open: () => {
      setStopping(true);
    },
    panel,
  };
}
