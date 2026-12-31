import { act, cleanup, render } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { sayInView } from "@/api/device-queries";
import { IN_USE_MS, SAY_EVERY_MS, useChatInView, useSayInView } from "@/lib/in-view";

vi.mock("@/api/device-queries", async (original) => ({
  ...(await original<object>()),
  sayInView: vi.fn(() => Promise.resolve()),
}));

const said = vi.mocked(sayInView);
let visibility: DocumentVisibilityState = "visible";

beforeEach(() => {
  vi.useFakeTimers();
  visibility = "visible";
  vi.spyOn(document, "visibilityState", "get").mockImplementation(() => visibility);
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  vi.useRealTimers();
  said.mockClear();
});

function Page({ chat }: { chat?: string }) {
  useSayInView(true);
  useChatInView(chat);
  return null;
}

const last = () => said.mock.lastCall?.[1];

/** Do `change`, and let the words it queues go out. */
const after = (change: () => void) =>
  act(async () => {
    change();
    await vi.advanceTimersByTimeAsync(0);
  });
const wait = (ms: number) => act(() => vi.advanceTimersByTimeAsync(ms));

test("a tab says what it shows while visible, that the person stopped using it, and that it is hidden", async () => {
  const { rerender } = render(<Page chat="r1" />);
  await wait(0);
  expect(last()).toMatchObject({ chat_run_id: "r1", used_s_ago: 0 });

  await wait(IN_USE_MS);
  expect(last()).toMatchObject({ chat_run_id: "r1", used_s_ago: IN_USE_MS / 1000 }); // in view, though nobody touches it

  await after(() => {
    rerender(<Page />);
  });
  expect(last()).toBeNull(); // no chat, and nobody there: nothing to say
  const count = said.mock.calls.length;
  await wait(SAY_EVERY_MS);
  expect(said.mock.calls).toHaveLength(count);

  await after(() => document.dispatchEvent(new Event("pointerdown")));
  expect(last()).toMatchObject({ chat_run_id: null, used_s_ago: 0 });

  visibility = "hidden";
  await after(() => document.dispatchEvent(new Event("visibilitychange")));
  expect(last()).toBeNull();
});

test("a tab's words go one at a time, the latest alone, and the last as the page ends waits for none", async () => {
  const { rerender } = render(<Page chat="r1" />);
  await wait(0);
  said.mockClear();

  let answer: () => void = vi.fn();
  said.mockImplementationOnce(() => new Promise<void>((resolve) => (answer = resolve)));
  await after(() => {
    rerender(<Page chat="r2" />);
  });
  await after(() => {
    rerender(<Page chat="r3" />);
  });
  await after(() => {
    rerender(<Page chat="r4" />);
  });
  const chats = () => said.mock.calls.map(([, view]) => view?.chat_run_id);
  expect(chats()).toEqual(["r2"]); // never a word without a chat in between

  await after(() => {
    answer();
  });
  expect(chats()).toEqual(["r2", "r4"]);

  said.mockImplementationOnce(() => new Promise<void>((resolve) => (answer = resolve)));
  await after(() => {
    rerender(<Page chat="r5" />);
  });
  visibility = "hidden";
  await after(() => document.dispatchEvent(new Event("visibilitychange")));
  expect(last()).not.toBeNull(); // waits for r5's
  window.dispatchEvent(new Event("pagehide"));
  expect(last()).toBeNull();
  await after(() => {
    answer();
  });
});
