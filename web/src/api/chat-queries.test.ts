import { QueryObserver } from "@tanstack/react-query";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { chatsQuery } from "@/api/chat-queries";
import type { Schemas } from "@/api/client";
import { createQueryClient } from "@/lib/query-client";
import { RUNNER_POLL_MS, SAFETY_NET_MS } from "@/lib/refresh-times";

beforeEach(() => {
  vi.useFakeTimers();
});
afterEach(() => {
  vi.useRealTimers();
});

type State = Schemas["ChatOut"]["state"];

/** How often the list of chats in `states` is read in the time just before its usual refresh. */
async function readsOf(states: State[]): Promise<number> {
  const queryFn = vi.fn(() =>
    Promise.resolve(states.map((state) => ({ state }) as Schemas["ChatOut"])),
  );
  const client = createQueryClient();
  const observer = new QueryObserver(client, { ...chatsQuery("acme"), queryFn });
  const stop = observer.subscribe(() => undefined);
  await vi.advanceTimersByTimeAsync(SAFETY_NET_MS - 1);
  stop();
  client.clear();
  return queryFn.mock.calls.length - 1; // the first read aside
}

test.each<State>(["answering", "committing_plan", "opening_pr", "saving_draft", "paused"])(
  "the list is polled while one of its chats is %s",
  async (state) => {
    expect(await readsOf(["draft", state])).toBe(Math.ceil(SAFETY_NET_MS / RUNNER_POLL_MS) - 1);
  },
);

test("the list is not polled while its chats wait on the person, are in review or drafts", async () => {
  const waiting: State[] = ["your_turn", "ready_to_commit", "ready_for_pr", "in_review", "draft"];
  expect(await readsOf(waiting)).toBe(0);
});
