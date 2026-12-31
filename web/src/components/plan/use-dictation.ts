import { useLocation } from "@tanstack/react-router";
import { useEffect, useLayoutEffect, useRef, useState } from "react";

// Dictation (docs/spec/ui-chats.md, Dictation): the browser's own speech recognition writing into a composer's field,
// after what it held. It follows the browser's language, and fact neither receives nor keeps the audio.

/** What is used of the browser's `SpeechRecognition`, which TypeScript's DOM library does not declare. */
export interface Recogniser {
  continuous: boolean;
  interimResults: boolean;
  lang: string;
  onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
}

type SpeechWindow = Partial<
  Record<"SpeechRecognition" | "webkitSpeechRecognition", new () => Recogniser>
>;

/** One recogniser at work: what the field held, and what it last wrote there. */
interface Listening {
  recogniser: Recogniser;
  held: string;
  written: string;
}

const REFUSED = "The microphone was refused: allow it for this site in your browser to dictate.";

/** The line of an error that stopped dictation; none for silence or our own `abort`. */
function errorLine(error: string): string | undefined {
  if (error === "no-speech" || error === "aborted") return undefined;
  if (error === "not-allowed" || error === "service-not-allowed") return REFUSED;
  return `Dictation stopped: ${error}.`;
}

/** The field's text with the words spoken after what it held. */
function after(held: string, spoken: string) {
  if (!spoken) return held;
  return held && !/\s$/.test(held) ? `${held} ${spoken}` : `${held}${spoken}`;
}

/** The seconds since `since`, counted while it is set. */
function useSeconds(since: number | undefined) {
  const [now, setNow] = useState(0);
  useEffect(() => {
    if (since === undefined) return;
    const timer = setInterval(() => {
      setNow(Date.now());
    }, 1_000);
    return () => {
      clearInterval(timer);
    };
  }, [since]);
  return since === undefined ? 0 : Math.max(0, Math.floor((now - since) / 1_000));
}

/**
 * Dictation into the field holding `value`. `stop` keeps the words, and takes the recogniser's last ones while the field
 * is left as it wrote it; `cancel` takes nothing more. It cancels itself once the field changes by another hand, the
 * composer is `off`, or the person leaves the chat.
 */
export function useDictation({
  value,
  onText,
  off,
}: {
  value: string;
  onText: (text: string) => void;
  off: boolean;
}) {
  const speech = window as unknown as SpeechWindow;
  const Speech = speech.SpeechRecognition ?? speech.webkitSpeechRecognition;
  const current = useRef<Listening>(undefined);
  const write = useRef(onText);
  const [since, setSince] = useState<number>();
  const [error, setError] = useState<string>();
  const seconds = useSeconds(since);
  const pathname = useLocation({ select: (location) => location.pathname });

  const cancel = () => {
    const listening = current.current;
    current.current = undefined;
    listening?.recogniser.abort();
    setSince(undefined);
  };
  // before the next result: a layout effect runs as the field's text is committed
  useLayoutEffect(() => {
    write.current = onText;
    if (current.current && (off || current.current.written !== value)) cancel();
  });
  useEffect(() => cancel, [pathname]);

  const start = () => {
    if (!Speech) return;
    cancel();
    const recogniser = new Speech();
    const listening = { recogniser, held: value, written: value };
    recogniser.continuous = true;
    recogniser.interimResults = true;
    recogniser.lang = navigator.language; // else the page's `lang`
    recogniser.onresult = ({ results }) => {
      if (current.current !== listening) return;
      const spoken = Array.from(results, (result) => result[0]?.transcript ?? "").join("");
      listening.written = after(listening.held, spoken.trim());
      write.current(listening.written);
    };
    recogniser.onerror = (event) => {
      if (current.current !== listening) return;
      setError(errorLine(event.error));
      setSince(undefined);
    };
    recogniser.onend = () => {
      if (current.current !== listening) return;
      current.current = undefined;
      setSince(undefined);
    };
    current.current = listening;
    setError(undefined);
    setSince(Date.now());
    recogniser.start();
  };

  return {
    supported: Speech !== undefined,
    listening: since !== undefined,
    seconds,
    error,
    start,
    stop: () => {
      current.current?.recogniser.stop();
      setSince(undefined);
    },
    cancel,
  };
}

export type Dictation = ReturnType<typeof useDictation>;
