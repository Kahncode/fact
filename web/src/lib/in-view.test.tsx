import { act, cleanup, render } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";

import { sayInView } from "@/api/device-queries";
import { IN_USE_MS, SAY_EVERY_MS, useChatInView, useSayInView } from "@/lib/in-view";

vi.mock("@/api/device-queries", () => ({ sayInView: vi.fn(() => Promise.resolve()) }));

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

test("a tab says what it shows while visible, that the person stopped using it, and that it is hidden", () => {
  const { rerender } = render(<Page chat="r1" />);
  expect(last()).toEqual({ chat_run_id: "r1", in_use: true });

  act(() => {
    vi.advanceTimersByTime(IN_USE_MS);
  });
  expect(last()).toEqual({ chat_run_id: "r1", in_use: false }); // in view, though nobody touches it

  rerender(<Page />);
  expect(last()).toBeNull(); // no chat, and nobody there: nothing to say
  const count = said.mock.calls.length;
  act(() => {
    vi.advanceTimersByTime(SAY_EVERY_MS);
  });
  expect(said.mock.calls).toHaveLength(count);

  document.dispatchEvent(new Event("pointerdown"));
  expect(last()).toEqual({ chat_run_id: null, in_use: true });

  visibility = "hidden";
  document.dispatchEvent(new Event("visibilitychange"));
  expect(last()).toBeNull();
});
