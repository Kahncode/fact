import { useState } from "react";

/**
 * A composer's text. It opens with `handed`, what a button asked of a chat already going (`HistoryState.message`), else
 * with `first`. A button pressed on the chat's own page hands its message over later: it goes after what is typed.
 */
export function useComposing(handed: string | undefined, first = "") {
  const [composing, setComposing] = useState(handed ?? first);
  const [taken, setTaken] = useState(handed);
  if (handed !== taken) {
    setTaken(handed); // forgotten once sent, so the same message may be handed over again
    if (handed) {
      setComposing(composing.trim() ? `${composing.trimEnd()}\n${handed}` : handed);
    }
  }
  return [composing, setComposing] as const;
}
