import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { FLUSH_MS, OutputStream } from "@/lib/output-stream";

// The stream renders a chunk that comes after a quiet spell at once, and a burst once it is over: an interactive
// turn's reply, sent in batches about 100 ms apart, shows each batch as it arrives.

class FakeSource extends EventTarget {
  static last: FakeSource | undefined;
  static readonly CLOSED = 2;
  readyState = 1;
  onopen: (() => void) | null = null;
  onerror: (() => void) | null = null;
  constructor(readonly url: string) {
    super();
    FakeSource.last = this;
  }
  close() {
    this.readyState = FakeSource.CLOSED;
  }
  output(offset: number, text: string) {
    this.dispatchEvent(new MessageEvent("output", { data: JSON.stringify({ offset, text }) }));
  }
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.stubGlobal("EventSource", FakeSource);
});

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

test("each batch after a quiet spell renders at once, a burst renders once it is over", () => {
  const stream = new OutputStream(
    { run_id: "r1", stage_id: "plan", attempt: 1 },
    "transcript",
    (line) => line,
  );
  const rendered: number[] = [];
  stream.subscribe(() => rendered.push(stream.getSnapshot().count));
  const source = FakeSource.last;
  if (!source) throw new Error("the stream opened no source");

  source.output(2, "a\n");
  expect(stream.getSnapshot().items).toEqual(["a"]); // at once, on no timer

  vi.advanceTimersByTime(100); // the next batch, 100 ms later
  source.output(4, "b\n");
  expect(stream.getSnapshot().items).toEqual(["a", "b"]);

  source.output(6, "c\n"); // a burst: held until it is over
  source.output(8, "d\n");
  expect(stream.getSnapshot().count).toBe(2);
  vi.advanceTimersByTime(FLUSH_MS);
  expect(stream.getSnapshot().items).toEqual(["a", "b", "c", "d"]);
  expect(rendered.at(-1)).toBe(4);
});
