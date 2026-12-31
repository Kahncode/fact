import { act } from "@testing-library/react";
import { onTestFinished, vi } from "vitest";

import type { Recogniser } from "@/components/plan/use-dictation";

// The browser's speech recognition, which jsdom lacks: each recogniser made is kept, for the test to speak through.

export class FakeRecogniser implements Recogniser {
  static made: FakeRecogniser[] = [];
  continuous = false;
  interimResults = false;
  lang = "";
  onresult: Recogniser["onresult"] = null;
  onerror: Recogniser["onerror"] = null;
  onend: Recogniser["onend"] = null;
  start = vi.fn<() => void>();
  stop = vi.fn<() => void>();
  abort = vi.fn<() => void>();

  constructor() {
    FakeRecogniser.made.push(this);
  }

  /** The session's results so far, each the words of one utterance. */
  say(...utterances: string[]) {
    act(() => {
      this.onresult?.({ results: utterances.map((transcript) => [{ transcript }]) });
    });
  }

  fail(error: string) {
    act(() => {
      this.onerror?.({ error });
      this.onend?.();
    });
  }

  end() {
    act(() => {
      this.onend?.();
    });
  }
}

/** Give the browser speech recognition, under `name`, until the test ends. */
export function stubSpeech(name = "webkitSpeechRecognition") {
  FakeRecogniser.made = [];
  vi.stubGlobal(name, FakeRecogniser);
  onTestFinished(() => {
    vi.unstubAllGlobals();
  });
}

/** The recogniser Dictate made last. */
export function recogniser() {
  const last = FakeRecogniser.made.at(-1);
  if (!last) throw new Error("no recogniser was made");
  return last;
}
