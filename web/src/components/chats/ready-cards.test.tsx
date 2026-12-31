import { act, fireEvent, screen, within } from "@testing-library/react";
import { sse } from "msw";
import { useState } from "react";
import { afterEach, expect, test, vi } from "vitest";

import type { ReadyChat } from "@/api/device-queries";
import { CARD_MS, ReadyCards } from "@/components/chats/ready-cards";
import { useChatInView } from "@/lib/in-view";
import { useLiveUpdates } from "@/lib/live-updates";
import { useReadyChats } from "@/lib/ready-chats";
import { renderWithRouter } from "@/test/render";
import { http, server } from "@/test/server";

// a hint's refetch waits for its window's end: a short one here, its real length is `live-updates.refetch.test.tsx`'s
vi.mock("@/lib/refresh-times", async (original) => ({
  ...(await original<object>()),
  WINDOW_MS: { chat: 20, open: 20, count: 20, list: 20, insights: 20 },
}));

function reply(name: string, message: number, over: Partial<ReadyChat> = {}): ReadyChat {
  return {
    key: `fact:atlas/${name}`,
    title: name,
    project: "atlas",
    run_id: `run-${name}`,
    message_id: message,
    state: "your_turn",
    said_s_ago: 0,
    card: true,
    ...over,
  };
}

const cards = () =>
  within(screen.getByRole("status", { name: "Chats ready for you" }))
    .getAllByRole("button", { name: /^(?!Dismiss)/ })
    .map((card) => card.textContent);
const dismissals = () => screen.queryAllByRole("button", { name: /^Dismiss/ });

afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

/** The cards over a page, which shows the chat of `inView`; `answer` is what the API says next. */
async function page(inView?: string) {
  let set: (chats: ReadyChat[]) => void = () => undefined;
  function Page() {
    const [chats, setChats] = useState<ReadyChat[]>([]);
    set = setChats;
    useChatInView(inView);
    return <ReadyCards chats={chats} />;
  }
  const { router } = renderWithRouter(<Page />);
  await screen.findByRole("status");
  vi.useFakeTimers();
  return {
    router,
    answer: (...chats: ReadyChat[]) => {
      act(() => {
        set(chats);
      });
    },
  };
}

const pass = (ms: number) => {
  act(() => {
    vi.advanceTimersByTime(ms);
  });
};

test("a reply shows a card, one per chat, a newer one in its place, and a press opens the chat", async () => {
  const { router, answer } = await page();
  answer(reply("Retry", 1), reply("Edit", 2, { state: "ready_for_pr" }));
  expect(cards()).toEqual(["RetryatlasYour turn", "EditatlasReady for PR"]);
  pass(CARD_MS - 1);
  answer(reply("Retry", 3, { state: "ready_to_commit" }), reply("Edit", 2));
  expect(cards()).toEqual(["RetryatlasReady to commit", "EditatlasReady for PR"]);
  pass(1); // the newer reply has its own 4 seconds
  expect(cards()).toEqual(["RetryatlasReady to commit"]);

  vi.useRealTimers();
  fireEvent.click(screen.getByRole("button", { name: /^Retry/ }));
  await expect.poll(() => router.state.location.pathname).toMatch("/projects/atlas/chats/");
  expect(router.state.location.pathname).toContain("Retry");
  expect(dismissals()).toEqual([]);
});

test("a reply shows none in view here, elsewhere in use, or from before the tab was shown", async () => {
  const { answer } = await page("run-Open");
  const unseen = [reply("Open", 1), reply("Elsewhere", 2, { card: false })];
  answer(...unseen, reply("Before", 3, { said_s_ago: 60 }));
  expect(dismissals()).toEqual([]);
  answer(reply("Elsewhere", 2)); // they come to this browser: that reply is no news
  expect(dismissals()).toEqual([]);
});

test("a card leaves after 4 seconds, stays while hovered or touched, and goes when closed or swiped", async () => {
  const { answer } = await page();
  answer(reply("Retry", 1));
  const card = () => screen.getByRole("button", { name: /^Retry/ });
  fireEvent.pointerEnter(card());
  pass(CARD_MS * 3);
  expect(dismissals()).toHaveLength(1);
  fireEvent.pointerLeave(card());
  pass(CARD_MS - 1);
  expect(dismissals()).toHaveLength(1);
  pass(1);
  expect(dismissals()).toEqual([]);

  answer(reply("Retry", 2));
  fireEvent.click(screen.getByRole("button", { name: "Dismiss Retry" }));
  expect(dismissals()).toEqual([]);

  answer(reply("Retry", 3));
  const swipe = (to: number) => {
    fireEvent.pointerDown(card(), { clientX: 200 });
    fireEvent.pointerMove(card(), { clientX: to });
    fireEvent.pointerUp(card(), { clientX: to });
  };
  swipe(170); // too short: it goes back
  expect(dismissals()).toHaveLength(1);
  swipe(80);
  expect(dismissals()).toEqual([]);
});

test("the hint of a reply shows its card, with notifications refused", async () => {
  vi.stubGlobal("Notification", { permission: "denied" });
  let chats: ReadyChat[] = [];
  let send: ((change: object) => void) | undefined;
  server.use(
    http.get("/api/v1/account/ready-chats", ({ response }) => response(200).json(chats)),
    sse(`${window.location.origin}/api/v1/stream`, ({ client }) => {
      send = (change) => {
        client.send({ data: JSON.stringify(change) });
      };
    }),
  );
  function Shell() {
    useLiveUpdates(["project:demo", "notifications"]);
    const ready = useReadyChats(true);
    return ready && <ReadyCards chats={ready} />;
  }
  renderWithRouter(<Shell />);
  await screen.findByRole("status");
  await expect.poll(() => send !== undefined).toBe(true);
  chats = [reply("Retry", 1)];
  send?.({ type: "chat", id: "run-Retry", project: "atlas", run: "run-Retry" });
  expect(await screen.findByRole("button", { name: /^Retry/ })).toBeInTheDocument();
});
