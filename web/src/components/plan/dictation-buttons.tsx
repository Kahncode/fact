import { Icon } from "@/components/icons";
import type { Dictation } from "@/components/plan/use-dictation";
import { Button } from "@/components/ui/button";
import { StatusDot } from "@/components/ui/status-dot";

// The composer's dictation (docs/design/components-product.md, Composer): Dictate beside Attach files, the time in its
// place while it listens, and Stop in Send's.

/** Dictate, or the time listened; nothing in a browser without speech recognition. */
export function DictateButton({
  dictation,
  disabled,
}: {
  dictation: Dictation;
  disabled: boolean;
}) {
  const { supported, listening, seconds, start } = dictation;
  if (!supported) return null;
  if (listening) {
    const time = `${String(Math.floor(seconds / 60))}:${String(seconds % 60).padStart(2, "0")}`;
    return (
      <span
        role="status"
        aria-label="Dictating"
        aria-live="off" // not read out each second
        className="inline-flex min-h-9 items-center gap-2 px-2 text-xs text-muted-foreground"
      >
        <StatusDot status="failed" size={8} pulse />
        <span className="font-mono">{time}</span>
      </span>
    );
  }
  return (
    <Button
      writes
      type="button"
      size="icon"
      variant="secondary"
      className="max-lg:size-11"
      aria-label="Dictate"
      disabled={disabled}
      onClick={start}
    >
      <Icon name="dictate" />
    </Button>
  );
}

/** Stop, in Send's place: the words stay and nothing is sent. Its icon alone on a narrow window. */
export function StopDictating({ dictation, narrow }: { dictation: Dictation; narrow: boolean }) {
  return (
    <Button
      type="button"
      size={narrow ? "icon" : "default"}
      className={narrow ? "ml-auto max-lg:w-11" : undefined}
      aria-label={narrow ? "Stop dictating" : undefined}
      onClick={dictation.stop}
    >
      <Icon name="stop" />
      {!narrow && "Stop"}
    </Button>
  );
}
