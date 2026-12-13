import { useMemo, useSyncExternalStore } from "react";

import { stepOutputUrl, type OutputName, type StepAttempt } from "@/api/run-queries";

// A step's output, followed live (docs/spec/10-observability.md, How data flows):
// `GET /api/v1/runs/<run>/stages/<stage>/attempts/<n>/output/<name>/stream?offset=N` (`stepOutputUrl`; the name is
// `log`, `transcript` or `raw_transcript`) sends the file from the offset, then each chunk appended to it (`output`, data `{offset, text}`, the offset also the event id), `reset` when a retried attempt
// emptied it, and `end` once the step ended and the whole file was sent. The browser reconnects by itself with
// `Last-Event-ID`, so a dropped stream resumes where it was; a closed one reopens from the last offset.

export type { OutputName, StepAttempt };
export type StreamState = "connecting" | "live" | "ended" | "error";

export interface OutputSnapshot<T> {
  /** Every complete line, mapped; append-only, so the first `count` stay as they are until a reset. */
  readonly items: readonly T[];
  readonly count: number;
  /** The last line while it has no newline yet. */
  readonly tail: string;
  readonly state: StreamState;
}

// A chunk that comes after a quiet spell renders at once: an interactive turn's reply arrives in batches about 100 ms
// apart, each shown as it arrives. The chunks that follow it within `FLUSH_MS` (a burst: a large file sent at once)
// render together, once, when it is over.
export const FLUSH_MS = 50;

interface OutputEvent {
  offset: number;
  text: string;
}

/** One output file's lines, with `map` applied once per line (a line it maps to undefined is dropped). */
export class OutputStream<T> {
  private items: T[] = [];
  private tail = "";
  private offset = 0;
  private state: StreamState = "connecting";
  private snapshot: OutputSnapshot<T>;
  private readonly listeners = new Set<() => void>();
  private source: EventSource | undefined;
  private timer: ReturnType<typeof setTimeout> | undefined;
  private flushedAt = -Infinity;

  constructor(
    private readonly step: StepAttempt,
    private readonly name: OutputName,
    private readonly map: (line: string) => T | undefined,
  ) {
    this.snapshot = this.take();
  }

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    if (this.listeners.size === 1) this.open();
    return () => {
      this.listeners.delete(listener);
      if (this.listeners.size === 0) this.close();
    };
  };

  getSnapshot = (): OutputSnapshot<T> => this.snapshot;

  private open() {
    if (this.state === "ended" || this.source) return;
    const source = new EventSource(stepOutputUrl(this.step, this.name, this.offset));
    this.source = source;
    source.onopen = () => {
      this.setState("live");
    };
    source.addEventListener("output", (event: MessageEvent<string>) => {
      const data = JSON.parse(event.data) as OutputEvent;
      this.append(data.text);
      this.offset = data.offset;
      this.setState("live");
    });
    source.addEventListener("reset", () => {
      this.items = [];
      this.tail = "";
      this.offset = 0;
      this.schedule();
    });
    source.addEventListener("end", () => {
      this.close();
      this.setState("ended");
    });
    source.onerror = () => {
      if (source.readyState === EventSource.CLOSED) {
        this.source = undefined;
        this.setState("error");
      }
    };
  }

  private close() {
    this.source?.close();
    this.source = undefined;
  }

  private append(text: string) {
    const lines = (this.tail + text).split("\n");
    this.tail = lines.pop() ?? "";
    for (const line of lines) {
      const item = this.map(line.endsWith("\r") ? line.slice(0, -1) : line);
      if (item !== undefined) this.items.push(item);
    }
    this.schedule();
  }

  private setState(state: StreamState) {
    if (this.state === state) return;
    this.state = state;
    if (state === "ended" && this.tail) {
      const last = this.map(this.tail); // a file that does not end with a newline
      this.tail = "";
      if (last !== undefined) this.items.push(last);
    }
    this.flush();
  }

  private schedule() {
    if (this.timer !== undefined) return;
    const wait = this.flushedAt + FLUSH_MS - Date.now();
    if (wait <= 0) {
      this.flush();
      return;
    }
    this.timer = setTimeout(() => {
      this.flush();
    }, wait);
  }

  private flush() {
    clearTimeout(this.timer);
    this.timer = undefined;
    this.flushedAt = Date.now();
    this.snapshot = this.take();
    for (const listener of this.listeners) listener();
  }

  private take(): OutputSnapshot<T> {
    return { items: this.items, count: this.items.length, tail: this.tail, state: this.state };
  }
}

/** Follows a step attempt's output for as long as the calling component is mounted. */
export function useOutputStream<T>(
  step: StepAttempt,
  name: OutputName,
  map: (line: string) => T | undefined,
): OutputSnapshot<T> {
  const { run_id, stage_id, attempt } = step;
  const stream = useMemo(
    () => new OutputStream({ run_id, stage_id, attempt }, name, map),
    [run_id, stage_id, attempt, name, map],
  );
  return useSyncExternalStore(stream.subscribe, stream.getSnapshot);
}
