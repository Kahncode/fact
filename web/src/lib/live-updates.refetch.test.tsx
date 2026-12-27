import { expect, test } from "vitest";

import {
  Stream,
  COUNT,
  INSIGHTS,
  LIST,
  OTHER_RUN,
  RUN,
  hint,
  page,
  pass,
  runHint,
  setUpStream,
  setVisibility,
  stream,
} from "@/lib/live-updates.fixtures";
import { API_POLL_MS, SAFETY_NET_MS, WINDOW_MS } from "@/lib/refresh-times";

// When an open page reads again what a hint made stale (docs/spec/ui.md, How fresh a page is).

setUpStream();

test("a burst of run hints refetches each query once per window of its group, at its end", async () => {
  const { reads } = await page([RUN, COUNT, LIST, INSIGHTS]);

  runHint("r1");
  await pass(WINDOW_MS.open - 1);
  expect(reads()).toEqual([0, 0, 0, 0]);
  await pass(1);
  expect(reads()).toEqual([1, 0, 0, 0]);

  for (let second = 5; second < 60; second += 1) {
    runHint("r1");
    await pass(1_000);
  }
  expect(reads()).toEqual([12, 6, 2, 0]); // in a minute: every 5, 10 and 30 seconds
  await pass(WINDOW_MS.insights - 60_000);
  expect(reads()[3]).toBe(1);
});

test("a hidden tab reads nothing; shown again, what a hint made stale is read once, and nothing without one", async () => {
  const { reads } = await page([RUN, LIST, OTHER_RUN, { key: ["version"], poll: API_POLL_MS }]);

  setVisibility("hidden");
  runHint("r1");
  await pass(WINDOW_MS.list);
  runHint("r1");
  await pass(SAFETY_NET_MS * 2);
  expect(reads()).toEqual([0, 0, 0, 0]);

  setVisibility("visible");
  await pass(0);
  expect(reads()).toEqual([1, 1, 0, 0]);

  setVisibility("hidden");
  await pass(API_POLL_MS / 2);
  setVisibility("visible");
  await pass(0);
  expect(reads()).toEqual([1, 1, 0, 0]);
});

test("coming back before a window ends does not end it sooner", async () => {
  const { reads } = await page([LIST]);

  runHint("r1");
  setVisibility("hidden");
  await pass(1_000);
  setVisibility("visible");
  await pass(WINDOW_MS.list - 1_001);
  expect(reads()).toEqual([0]);
  await pass(1);
  expect(reads()).toEqual([1]);
});

test("a stream lost and back refetches everything at once, or once the tab shows", async () => {
  const { reads } = await page([LIST, OTHER_RUN]);

  stream().onerror?.(); // the browser reconnects by itself
  stream().onopen?.();
  await pass(0);
  expect(reads()).toEqual([1, 1]);

  setVisibility("hidden");
  runHint("r2");
  stream().onerror?.();
  stream().onopen?.();
  await pass(WINDOW_MS.list);
  expect(reads()).toEqual([1, 1]);
  setVisibility("visible");
  await pass(WINDOW_MS.list);
  expect(reads()).toEqual([2, 2]);
});

test("a stream still refused as the tab shows opens at once, and its opening refetches everything once", async () => {
  const { reads } = await page([LIST, OTHER_RUN]);
  setVisibility("hidden");
  runHint("r2");
  await pass(WINDOW_MS.list);
  stream().readyState = Stream.CLOSED;
  stream().onerror?.();

  setVisibility("visible");
  expect(Stream.opened).toHaveLength(2);
  stream().onopen?.();
  await pass(WINDOW_MS.list);
  expect(reads()).toEqual([1, 1]);
});

test("what a hint made stale is still read after the page moved to other topics", async () => {
  const { reads, follow } = await page([{ key: ["notifications", "needs-you"] }]);

  hint({ type: "notification", id: "7" });
  await pass(1_000);
  follow(["project:demo", "notifications"]);
  await pass(WINDOW_MS.count);

  expect(reads()).toEqual([1]);
});

test("lists and counts are read again every 5 minutes without a hint, the open run is not", async () => {
  const { reads } = await page([LIST, COUNT, RUN]);

  await pass(SAFETY_NET_MS);

  expect(reads()).toEqual([1, 1, 0]);
});
