import { Icon } from "@/components/icons";
import type { GateStop } from "@/components/needs-you/use-gate-stop";
import { Button } from "@/components/ui/button";
import { Kbd } from "@/components/ui/chip";
import { STOP_WORDS } from "@/lib/answer-words";

// A gate card's Stop button, which opens the run page's Stop form (`useGateStop`).

/** The Stop button, which opens Stop's form. */
export function StopButton({
  stop,
  busy,
  shortcuts,
}: {
  stop: GateStop;
  busy: boolean;
  shortcuts: boolean;
}) {
  return (
    <Button
      writes
      type="button"
      size="sm"
      variant="destructive"
      disabled={busy || stop.stopping}
      onClick={stop.open}
    >
      <Icon name={STOP_WORDS.icon} />
      {STOP_WORDS.label} {shortcuts && <Kbd>x</Kbd>}
    </Button>
  );
}
